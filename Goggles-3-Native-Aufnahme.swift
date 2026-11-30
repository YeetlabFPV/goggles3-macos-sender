import AppKit
import CoreImage
import CoreMedia
import CoreVideo
import Foundation
import ScreenCaptureKit
import VideoToolbox

struct EncoderError: LocalizedError {
    let status: OSStatus
    var errorDescription: String? { "VideoToolbox OSStatus \(status)" }
}

struct FrameTiming {
    var previous: Double?
    var count = 0
    var longGaps = 0
    var longestGap = 0.0

    mutating func record(at time: Double) {
        count += 1
        if let previous {
            let gap = (time - previous) * 1_000
            longestGap = max(longestGap, gap)
            if gap >= 25 { longGaps += 1 }
        }
        previous = time
    }

    mutating func report(over seconds: Double) -> String {
        let result = String(format: "%.1f fps, max gap %.1f ms, gaps >=25 ms: %d",
                            Double(count) / seconds, longestGap, longGaps)
        count = 0
        longGaps = 0
        longestGap = 0
        return result
    }
}

final class FPSOverlay {
    private let url: URL
    private let context = CIContext()
    private let colorSpace = CGColorSpaceCreateDeviceRGB()
    private var pool: CVPixelBufferPool?
    private var cachedLabel: CIImage?
    private var labelText = ""
    private var nextUpdate = 0.0

    init(path: String) {
        url = URL(fileURLWithPath: path)
        let attributes: [CFString: Any] = [
            kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_32BGRA,
            kCVPixelBufferWidthKey: 1920,
            kCVPixelBufferHeightKey: 1080,
            kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
        ]
        CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &pool)
    }

    func apply(to source: CVPixelBuffer) -> CVPixelBuffer {
        let now = ProcessInfo.processInfo.systemUptime
        if now >= nextUpdate {
            nextUpdate = now + 1
            if let text = try? String(contentsOf: url, encoding: .ascii), text != labelText {
                labelText = text
                let attributed = NSAttributedString(string: text, attributes: [
                    .font: NSFont.monospacedDigitSystemFont(ofSize: 22, weight: .medium),
                    .foregroundColor: NSColor.white,
                ])
                if let glyphs = CIFilter(name: "CIAttributedTextImageGenerator",
                                         parameters: ["inputText": attributed])?.outputImage {
                    let extent = glyphs.extent
                    let box = CIImage(color: CIColor(red: 0, green: 0, blue: 0, alpha: 0.55))
                        .cropped(to: extent.insetBy(dx: -6, dy: -4))
                    cachedLabel = glyphs.composited(over: box)
                        .transformed(by: CGAffineTransform(translationX: 24 - extent.minX,
                                                          y: 20 - extent.minY))
                }
            }
        }
        guard let cachedLabel, let pool else { return source }
        var destination: CVPixelBuffer?
        let status = CVPixelBufferPoolCreatePixelBufferWithAuxAttributes(
            nil, pool, [kCVPixelBufferPoolAllocationThresholdKey: 3] as CFDictionary, &destination)
        guard status == kCVReturnSuccess, let destination else { return source }
        let background = CIImage(cvPixelBuffer: source)
        context.render(cachedLabel.composited(over: background), to: destination,
                       bounds: background.extent, colorSpace: colorSpace)
        return destination
    }
}

final class NativeEncoder: NSObject, SCStreamOutput, SCStreamDelegate {
    private let capacity = DispatchSemaphore(value: 2)
    private let limit: Int
    private let overlay: FPSOverlay?
    private var emitted = 0
    private var session: VTCompressionSession!
    private let timingEnabled = ProcessInfo.processInfo.environment["SHRAMKO_NATIVE_TIMING"] == "1"
    private let timingLock = NSLock()
    private var captureTiming = FrameTiming()
    private var encoderTiming = FrameTiming()
    private var busyDrops = 0
    private var maxEncodeTime = 0.0
    private var lastReport = ProcessInfo.processInfo.systemUptime

    init(fps: Int32, bitrate: Int, limit: Int, overlay: FPSOverlay?) throws {
        self.limit = limit
        self.overlay = overlay
        super.init()
        var created: VTCompressionSession?
        let specification = [kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder: true] as CFDictionary
        let status = VTCompressionSessionCreate(
            allocator: nil, width: 1920, height: 1080, codecType: kCMVideoCodecType_H264,
            encoderSpecification: specification, imageBufferAttributes: nil,
            compressedDataAllocator: nil, outputCallback: nil, refcon: nil,
            compressionSessionOut: &created)
        guard status == noErr, let created else { throw EncoderError(status: status) }
        session = created
        let properties: [(CFString, CFTypeRef)] = [
            (kVTCompressionPropertyKey_RealTime, kCFBooleanTrue),
            (kVTCompressionPropertyKey_AllowFrameReordering, kCFBooleanFalse),
            (kVTCompressionPropertyKey_ProfileLevel, kVTProfileLevel_H264_High_AutoLevel),
            (kVTCompressionPropertyKey_ExpectedFrameRate, NSNumber(value: fps)),
            (kVTCompressionPropertyKey_AverageBitRate, NSNumber(value: bitrate * 1_000_000)),
            (kVTCompressionPropertyKey_MaxKeyFrameInterval, NSNumber(value: fps)),
            (kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration, NSNumber(value: 1)),
        ]
        for (key, value) in properties {
            let status = VTSessionSetProperty(created, key: key, value: value)
            if status != noErr {
                fputs("VideoToolbox property \(key): \(status)\n", stderr)
                throw EncoderError(status: status)
            }
        }
        let prepared = VTCompressionSessionPrepareToEncodeFrames(created)
        if prepared != noErr { throw EncoderError(status: prepared) }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fputs("Fensteraufnahme beendet: \(error.localizedDescription)\n", stderr)
        exit(1)
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard let metadata = (CMSampleBufferGetSampleAttachmentsArray(
            sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first,
            metadata[.status] as? Int == SCFrameStatus.complete.rawValue,
            let pixels = sample.imageBuffer else { return }

        let receivedAt = timingEnabled ? ProcessInfo.processInfo.systemUptime : nil
        let canEncode = capacity.wait(timeout: .now()) == .success
        if let receivedAt {
            timingLock.lock()
            captureTiming.record(at: receivedAt)
            if !canEncode { busyDrops += 1 }
            timingLock.unlock()
        }
        guard canEncode else { return }

        let status = VTCompressionSessionEncodeFrame(
            session, imageBuffer: overlay?.apply(to: pixels) ?? pixels, presentationTimeStamp: sample.presentationTimeStamp,
            duration: .invalid, frameProperties: nil, infoFlagsOut: nil
        ) { [self] status, _, compressed in
            defer { capacity.signal() }
            guard status == noErr, let compressed else { return }
            if let receivedAt {
                let encodedAt = ProcessInfo.processInfo.systemUptime
                timingLock.lock()
                encoderTiming.record(at: encodedAt)
                maxEncodeTime = max(maxEncodeTime, (encodedAt - receivedAt) * 1_000)
                timingLock.unlock()
            }
            write(compressed)
        }
        if status != noErr {
            capacity.signal()
            fputs("VideoToolbox EncodeFrame: \(status)\n", stderr)
            exit(1)
        }
    }

    func reportTiming() {
        guard timingEnabled else { return }
        timingLock.lock()
        let now = ProcessInfo.processInfo.systemUptime
        let seconds = max(now - lastReport, 0.001)
        let capture = captureTiming.report(over: seconds)
        let encode = encoderTiming.report(over: seconds)
        let maxEncode = String(format: "%.1f", maxEncodeTime)
        let dropped = busyDrops
        lastReport = now
        maxEncodeTime = 0
        busyDrops = 0
        timingLock.unlock()
        fputs("[timing] capture: \(capture) | encoder: \(encode) | max submit->encoded \(maxEncode) ms | encoder busy drops: \(dropped)\n", stderr)
    }

    private func write(_ sample: CMSampleBuffer) {
        guard let format = sample.formatDescription, let payload = sample.dataBuffer else { return }
        let startCode = Data([0, 0, 0, 1])
        let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
            as? [[CFString: Any]]
        let keyframe = attachments?.first?[kCMSampleAttachmentKey_NotSync] as? Bool != true
        var unit = startCode
        unit.append(contentsOf: [0x09, keyframe ? 0x10 : 0x30])
        var count = 0
        var header = Int32(0)
        guard CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
            format, parameterSetIndex: 0, parameterSetPointerOut: nil, parameterSetSizeOut: nil,
            parameterSetCountOut: &count, nalUnitHeaderLengthOut: &header) == noErr, header == 4 else { return }
        if keyframe {
            for index in 0..<count {
                var ptr: UnsafePointer<UInt8>?
                var size = 0
                guard CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                    format, parameterSetIndex: index, parameterSetPointerOut: &ptr, parameterSetSizeOut: &size,
                    parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil) == noErr, let ptr else { return }
                unit.append(startCode)
                unit.append(ptr, count: size)
            }
        }
        var bytes = Data(count: CMBlockBufferGetDataLength(payload))
        guard !bytes.isEmpty, bytes.withUnsafeMutableBytes({ buffer in
            CMBlockBufferCopyDataBytes(payload, atOffset: 0, dataLength: buffer.count,
                                       destination: buffer.baseAddress!)
        }) == noErr else { return }
        var offset = 0
        while offset + 4 <= bytes.count {
            let size = bytes[offset..<offset+4].reduce(0) { ($0 << 8) | Int($1) }
            offset += 4
            guard size > 0 && size <= bytes.count - offset else { return }
            unit.append(startCode)
            unit.append(contentsOf: bytes[offset..<offset+size])
            offset += size
        }
        guard offset == bytes.count else { return }
        do {
            try FileHandle.standardOutput.write(contentsOf: unit)
        } catch {
            exit(0)
        }
        emitted += 1
        if limit > 0 && emitted >= limit { exit(0) }
    }
}

@available(macOS 14.0, *)
final class WindowPicker: NSObject, SCContentSharingPickerObserver {
    private var continuation: CheckedContinuation<SCContentFilter, Error>?

    @MainActor func select() async throws -> SCContentFilter {
        let picker = SCContentSharingPicker.shared
        var config = SCContentSharingPickerConfiguration()
        config.allowedPickerModes = [.singleWindow]
        config.allowsChangingSelectedContent = false
        picker.defaultConfiguration = config
        picker.add(self)
        defer {
            picker.remove(self)
            picker.isActive = false
        }
        return try await withCheckedThrowingContinuation { continuation in
            self.continuation = continuation
            picker.isActive = true
            picker.present(using: .window)
        }
    }

    private func finish(_ result: Result<SCContentFilter, Error>) {
        DispatchQueue.main.async {
            guard let continuation = self.continuation else { return }
            self.continuation = nil
            continuation.resume(with: result)
        }
    }

    func contentSharingPicker(_ picker: SCContentSharingPicker,
                              didUpdateWith filter: SCContentFilter, for stream: SCStream?) {
        finish(.success(filter))
    }

    func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        finish(.failure(CancellationError()))
    }

    func contentSharingPickerStartDidFailWithError(_ error: Error) {
        finish(.failure(error))
    }
}

@main struct Main {
    @MainActor static func main() async {
        _ = NSApplication.shared
        do {
            let fps = Int32(CommandLine.arguments.dropFirst().first ?? "") ?? 60
            guard (1...120).contains(fps) else {
                fputs("Ungültige Bildrate.\n", stderr)
                exit(1)
            }
            let usePicker = ProcessInfo.processInfo.environment["SHRAMKO_NATIVE_PICK_WINDOW"] == "1"
            let filter: SCContentFilter
            if usePicker {
                NSApplication.shared.setActivationPolicy(.accessory)
                guard #available(macOS 14.0, *) else {
                    fputs("Die Fensterauswahl benötigt macOS 14 oder neuer.\n", stderr)
                    exit(1)
                }
                filter = try await WindowPicker().select()
            } else {
                let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
                let windows = content.windows.filter {
                    $0.owningApplication?.applicationName == "The Zone"
                        && $0.windowLayer == 0 && $0.frame.width >= 320 && $0.frame.height >= 180
                }
                guard let window = windows.max(by: {
                    $0.frame.width * $0.frame.height < $1.frame.width * $1.frame.height
                }) else {
                    fputs("Kein sichtbares The-Zone-Fenster gefunden. Öffne das Spiel im Fenstermodus.\n", stderr)
                    exit(1)
                }
                filter = SCContentFilter(desktopIndependentWindow: window)
            }

            let config = SCStreamConfiguration()
            config.width = 1920
            config.height = 1080
            config.minimumFrameInterval = CMTime(value: 1, timescale: fps)
            config.queueDepth = 3
            let overlay = ProcessInfo.processInfo.environment["SHRAMKO_NATIVE_FPS_FILE"].map(FPSOverlay.init(path:))
            config.pixelFormat = overlay == nil
                ? kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange : kCVPixelFormatType_32BGRA
            config.showsCursor = false
            let bitrate = Int(CommandLine.arguments.dropFirst(2).first ?? "") ?? 20
            let limit = Int(CommandLine.arguments.dropFirst(3).first ?? "") ?? 0
            let output = try NativeEncoder(fps: fps, bitrate: bitrate, limit: limit, overlay: overlay)
            let stream = SCStream(filter: filter,
                                  configuration: config, delegate: output)
            try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: DispatchQueue(label: "game-capture"))
            try await stream.startCapture()
            fputs("Fensteraufnahme läuft.\n", stderr)
            while true {
                try await Task.sleep(nanoseconds: 3_000_000_000)
                output.reportTiming()
            }
        } catch is CancellationError {
            fputs("Fensterauswahl abgebrochen.\n", stderr)
            exit(130)
        } catch {
            fputs("ScreenCaptureKit: \(error.localizedDescription)\n", stderr)
            exit(1)
        }
    }
}

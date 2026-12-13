#!/usr/bin/env swift
import CoreVideo
import Foundation
import ImageIO
import Vision

// macOS 12+, Xcode Command Line Tools. Frames must already have upright pixels.
// Use one directory per continuous shot, with zero-padded frame numbers in display order.
let usage = "Usage: swift person_matte.swift FRAMES_DIR MASKS_DIR"
struct MatteError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

func pgm(_ buffer: CVPixelBuffer) throws -> Data {
    guard CVPixelBufferGetPixelFormatType(buffer) == kCVPixelFormatType_OneComponent8,
          CVPixelBufferLockBaseAddress(buffer, .readOnly) == kCVReturnSuccess else {
        throw MatteError("Cannot read an 8-bit grayscale Vision buffer.")
    }
    defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
    let width = CVPixelBufferGetWidth(buffer), height = CVPixelBufferGetHeight(buffer)
    let stride = CVPixelBufferGetBytesPerRow(buffer)
    guard width > 0, height > 0, stride >= width, let base = CVPixelBufferGetBaseAddress(buffer) else {
        throw MatteError("Invalid Vision buffer dimensions or data.")
    }
    // Vision's native dimensions can differ from the input. Scale to the full frame before blending.
    // P5 grayscale: 0 = background, 255 = person, intermediate values = soft edges.
    var data = Data("P5\n\(width) \(height)\n255\n".utf8)
    let pixels = base.assumingMemoryBound(to: UInt8.self)
    for row in 0..<height { data.append(pixels.advanced(by: row * stride), count: width) }
    return data
}

func run() throws {
    guard CommandLine.arguments.count == 3 else { throw MatteError(usage) }
    let files = FileManager.default
    let source = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
    let output = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
    let frames = try files.contentsOfDirectory(at: source, includingPropertiesForKeys: nil, options: .skipsHiddenFiles)
        .filter { ["jpg", "jpeg", "png"].contains($0.pathExtension.lowercased()) }
        .sorted { $0.lastPathComponent < $1.lastPathComponent }
    guard !frames.isEmpty else { throw MatteError("No PNG, JPG or JPEG frames in \(source.path).") }
    var names = Set<String>()
    let targets = try frames.map { frame -> URL in
        let name = frame.deletingPathExtension().lastPathComponent + ".pgm"
        guard names.insert(name.lowercased()).inserted else { throw MatteError("Duplicate output name: \(name)") }
        let target = output.appendingPathComponent(name)
        guard !files.fileExists(atPath: target.path) else { throw MatteError("Output exists: \(target.path)") }
        return target
    }
    try files.createDirectory(at: output, withIntermediateDirectories: true)
    let handler = VNSequenceRequestHandler()
    let request = VNGeneratePersonSegmentationRequest()
    request.qualityLevel = .accurate
    request.outputPixelFormat = kCVPixelFormatType_OneComponent8
    for (index, pair) in zip(frames, targets).enumerated() {
        let (frame, target) = pair
        do {
            try autoreleasepool {
                guard let source = CGImageSourceCreateWithURL(frame as CFURL, nil),
                      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
                    throw MatteError("Cannot decode input frame.")
                }
                try handler.perform([request], on: image, orientation: .up)
                guard let mask = request.results?.first?.pixelBuffer else { throw MatteError("Vision returned no mask.") }
                try pgm(mask).write(to: target, options: .withoutOverwriting)
            }
        } catch {
            throw MatteError("\(frame.lastPathComponent): \(error.localizedDescription) (\(index) earlier masks written)")
        }
    }
    print("Wrote \(frames.count) grayscale PGM masks to \(output.path).")
}

do { try run() } catch {
    FileHandle.standardError.write(Data("Error: \(error.localizedDescription)\n".utf8))
    exit(1)
}

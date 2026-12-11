// Writes a grayscale mask of the main subject. Uses the macOS "lift subject" model (macOS 14+).
// Usage: swift cutout.swift photo.heic mask.png
import CoreImage
import Vision

let args = CommandLine.arguments
guard args.count == 3, let photo = CIImage(contentsOf: URL(fileURLWithPath: args[1]), options: [.applyOrientationProperty: true]) else {
  fatalError("usage: swift cutout.swift photo mask.png")
}
let handler = VNImageRequestHandler(ciImage: photo)
let request = VNGenerateForegroundInstanceMaskRequest()
try handler.perform([request])
guard let result = request.results?.first else { fatalError("no subject found in the photo") }
let mask = CIImage(cvPixelBuffer: try result.generateScaledMaskForImage(forInstances: result.allInstances, from: handler))
try CIContext().writePNGRepresentation(
  of: mask, to: URL(fileURLWithPath: args[2]), format: .L8, colorSpace: CGColorSpace(name: CGColorSpace.linearGray)!)

import Foundation
import Vision
import CoreGraphics
import ImageIO

// Each line of stdin is a local image path. Report normalized top-left coordinates.
struct Hit: Encodable {
    let text: String
    let confidence: Float
    let box: [Double]
    let alternatives: [String]
}
struct Result: Encodable {
    let file: String
    let hits: [Hit]
    let error: String?
}
let requested = Array(CommandLine.arguments.dropFirst())
let languages = requested.isEmpty ? ["ru-RU", "en-US"] : requested
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
request.minimumTextHeight = 0.012
let available = try request.supportedRecognitionLanguages()
let active = languages.filter { available.contains($0) }
if active.isEmpty {
    FileHandle.standardError.write(Data("Requested language unavailable. Supported: \(available)\n".utf8))
    exit(2)
}
request.recognitionLanguages = active
let encoder = JSONEncoder()
encoder.outputFormatting = [.withoutEscapingSlashes, .sortedKeys]
func recognize(_ path:String) -> Result {
    do {
        let h = VNImageRequestHandler(url:URL(fileURLWithPath:path),options:[:])
        try h.perform([request])
        let results:[Hit] = (request.results ?? []).compactMap { observation in
            let options = observation.topCandidates(3)
            guard let top = options.first else { return nil }
            let r = observation.boundingBox
            return Hit(text: top.string, confidence: top.confidence,
                       box: [r.minX, 1-r.maxY, r.width, r.height].map { Double(($0*10000).rounded())/10000.0 },
                       alternatives: options.dropFirst().map{$0.string})
        }
        return Result(file:path, hits:results, error:nil)
    } catch { return Result(file:path,hits:[],error:String(describing:error)) }
}
while let path = readLine() {
    if path.isEmpty { continue }
    try autoreleasepool {
        let row = try encoder.encode(recognize(path))
        FileHandle.standardOutput.write(row)
        FileHandle.standardOutput.write(Data([10]))
    }
}

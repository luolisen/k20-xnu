// Only return a known alert classification. Never emit recognized strings, account data or pixels.
import Foundation
import Vision
import ImageIO

guard CommandLine.arguments.count == 2,
      let image = CGImageSourceCreateWithURL(URL(fileURLWithPath:CommandLine.arguments[1]) as CFURL,nil),
      let pixel = CGImageSourceCreateImageAtIndex(image,0,nil),
      pixel.width == 1080, pixel.height == 2340 else {exit(2)}
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.recognitionLanguages = ["en-US","zh-Hans"]
req.usesLanguageCorrection = false
do {
    try VNImageRequestHandler(url:URL(fileURLWithPath:CommandLine.arguments[1]),options:[:]).perform([req])
} catch {exit(3)}
let words = ["verification failed","mid is invalid.","ok"]
var rows = [Int:CGFloat]()
for obs in req.results ?? [] {
    guard let t = obs.topCandidates(1).first?.string.trimmingCharacters(in:.whitespacesAndNewlines).lowercased(),
          let k = words.firstIndex(of:t), (0.36...0.61).contains(obs.boundingBox.midY) else {continue}
    if rows[k] != nil {exit(4)}
    rows[k] = obs.boundingBox.midY
}
guard let heading=rows[0], let body=rows[1], let ok=rows[2],
      heading > body, body > ok, heading - ok < 0.17 else {exit(5)}
print("verification_failed_mid_invalid")

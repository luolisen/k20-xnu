// Emit the iOS Compass degree label only. Never output unrecognized text.
import Foundation
import Vision
import ImageIO

guard CommandLine.arguments.count==2,
    let src=CGImageSourceCreateWithURL(URL(fileURLWithPath:CommandLine.arguments[1]) as CFURL,nil),
    let bitmap=CGImageSourceCreateImageAtIndex(src,0,nil),bitmap.width==1080,bitmap.height==2340 else { exit(2) }
let request=VNRecognizeTextRequest()
request.recognitionLevel = .fast
request.usesLanguageCorrection = false
request.recognitionLanguages = ["en-US"]
try VNImageRequestHandler(cgImage:bitmap,options:[:]).perform([request])
let pattern=try NSRegularExpression(pattern:"^([0-9]{1,3})[°º]([NSEW]{1,2})$")
var found=[String]()
for row in request.results ?? [] {
    guard row.boundingBox.midY>0.15,row.boundingBox.midY<0.28,row.boundingBox.height>0.035,
          let candidate=row.topCandidates(1).first else { continue }
    let s=candidate.string.uppercased().filter{ !$0.isWhitespace } as NSString
    if let m=pattern.firstMatch(in:s as String,range:NSRange(location:0,length:s.length)) {
        found.append(s.substring(with:m.range(at:1))+" "+s.substring(with:m.range(at:2)))
    }
}
guard found.count==1 else { exit(3) }
print(found[0])

import Foundation
import Vision
import ImageIO

let keys = ["welcome to the","app store","continue","apps","games","loading","connect","retry","today","arcade","search","pages","get","sign in","apple id","password","account","terms","agree","email","verification","bluetooth","discoverable","null","raphael","iphone","my devices","other devices","wifi","wi-fi","wifi settings","choose a network","networks","settings","brightness","battery","devices","unavailable","connected","not connected","airplane mode","cellular","personal hotspot","turn on","no sim","developer","display","usage","dark","light","charging"]
for file in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath:file)
    guard let s=CGImageSourceCreateWithURL(url as CFURL,nil),let bitmap=CGImageSourceCreateImageAtIndex(s,0,nil) else {continue}
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    req.recognitionLanguages = ["en-US"]
    try VNImageRequestHandler(cgImage:bitmap,options:[:]).perform([req])
    let rows=req.results ?? []
    let matches=rows.compactMap { row -> String? in
        let p=Int((1-row.boundingBox.midY)*100)
        guard let s=row.topCandidates(1).first?.string.lowercased() else{return nil}
        let labels=keys.filter{s.contains($0)}
        return labels.isEmpty ? nil : "\(p)=" + labels.joined(separator:"/")
    }
    print(url.lastPathComponent,bitmap.width,bitmap.height,"lines",rows.count,matches.joined(separator:" "))
}

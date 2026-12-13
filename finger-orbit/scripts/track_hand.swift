// Run with: swift track_hand.swift VIDEO START END HZ X0,Y0,X1,Y1 > points.json
// ROI values use normalized displayed pixels, with (0,0) in the upper left.
import AVFoundation
import Foundation
import Vision

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
let args = Array(CommandLine.arguments.dropFirst())
guard args.count==5,let start=Double(args[1]),let end=Double(args[2]),let hz=Double(args[3]),
      start.isFinite,end.isFinite,hz.isFinite,start>=0,end>start,hz>0,hz<=120 else {
    fail("Usage: swift track_hand.swift VIDEO START END HZ X0,Y0,X1,Y1")
}
let roi = args[4].split(separator:",").compactMap{Double($0)}
guard roi.count==4,roi.allSatisfy({$0.isFinite && (0...1).contains($0)}),
      roi[0]<roi[2],roi[1]<roi[3] else {fail("ROI must use upper-left normalized x0,y0,x1,y1 in [0,1].")}
func point(_ obs:VNHumanHandPoseObservation,_ joint:VNHumanHandPoseObservation.JointName) throws -> [Double]{
    let p=try obs.recognizedPoint(joint)
    return [p.location.x,1.0-p.location.y,Double(p.confidence)]
}
let asset=AVURLAsset(url:URL(fileURLWithPath:args[0]))
guard end<=asset.duration.seconds+0.00001 else {fail("End is outside the supplied video.")}
let generator=AVAssetImageGenerator(asset:asset)
generator.appliesPreferredTrackTransform=true
generator.maximumSize=CGSize(width:960,height:960)
generator.requestedTimeToleranceBefore=CMTime(value:1,timescale:60000)
generator.requestedTimeToleranceAfter=CMTime(seconds:0.5/hz,preferredTimescale:60000)
let req=VNDetectHumanHandPoseRequest()
req.maximumHandCount=4
let joints:[(String,VNHumanHandPoseObservation.JointName)]=[
    ("tip",.indexTip),("dip",.indexDIP),("pip",.indexPIP),("mcp",.indexMCP),
    ("thumb",.thumbTip),("mid",.middleTip),("wrist",.wrist)
]
var rows=[[String:Any]]()
var lastTime = -Double.infinity
var lastPalm:[Double]?
do {
 for i in 0..<Int(ceil((end-start)*hz)) {
    try autoreleasepool {
        let target=start+Double(i)/hz
        if target>=end {return}
        var actual=CMTime.zero
        let image=try generator.copyCGImage(at:CMTime(seconds:target,preferredTimescale:60000),actualTime:&actual)
        let t=actual.seconds
        if t<=lastTime || t>=end {return}
        try VNImageRequestHandler(cgImage:image).perform([req])
        var candidates=[(VNHumanHandPoseObservation,[Double])]()
        for obs in req.results ?? [] {
            let tip=try point(obs,.indexTip)
            if tip[2]>=0.48 && (roi[0]...roi[2]).contains(tip[0]) && (roi[1]...roi[3]).contains(tip[1]) {
                candidates.append((obs,tip))
            }
        }
        if candidates.count>1 {
            fail(String(format:"Two fingertips match ROI at %.3fs; tighten the ROI or mark this span manually.",t))
        }
        guard let (hand,tip)=candidates.first else {return}
        let palm=try point(hand,.indexMCP)
        if let previous=lastPalm,palm[2]>=0.45,previous[2]>=0.45,
           hypot(palm[0]-previous[0],palm[1]-previous[1])>0.28 && t-lastTime<0.25 {
            fail(String(format:"Uncertain hand identity at %.3fs; split the span or mark the points manually.",t))
        }
        var row:[String:Any]=["t":t,"x":tip[0],"y":tip[1],"confidence":tip[2]]
        for (name,k) in joints {row[name]=try point(hand,k)}
        rows.append(row);lastTime=t;lastPalm=palm
    }
 }
 guard rows.count>=6 else {fail("Fewer than six confident points. Review the ROI or mark the fingertip manually.")}
 let result=try JSONSerialization.data(withJSONObject:["samples":rows],options:[.prettyPrinted,.sortedKeys])
 FileHandle.standardOutput.write(result)
 FileHandle.standardOutput.write(Data("\n".utf8))
} catch {
    fail(error.localizedDescription)
}

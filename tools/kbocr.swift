// 本地文字识别工具：调用 macOS 内置 Vision 框架，不依赖任何第三方库，全程离线。
// 编译：swiftc -O -o tools/bin/kbocr tools/kbocr.swift -framework Vision -framework AppKit
// 用法：tools/bin/kbocr [--max-side 1200] <图片路径>...
// 输出：JSON 数组，每项 {path, text, chars, elapsed, ok}
import AppKit
import Foundation
import Vision

let defaultMaxSide: CGFloat = 1200

/// 读取图片并把长边缩放到 maxSide，避免大图让识别耗时暴涨。
func loadImage(_ path: String, maxSide: CGFloat) -> CGImage? {
    guard let image = NSImage(contentsOfFile: path),
          var cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        return nil
    }
    let width = CGFloat(cg.width)
    let height = CGFloat(cg.height)
    let longest = max(width, height)
    if longest <= maxSide || longest <= 0 {
        return cg
    }
    let scale = maxSide / longest
    let targetWidth = max(1, Int(width * scale))
    let targetHeight = max(1, Int(height * scale))
    guard let context = CGContext(
        data: nil, width: targetWidth, height: targetHeight,
        bitsPerComponent: 8, bytesPerRow: 0,
        space: CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else {
        return cg
    }
    context.interpolationQuality = .high
    context.draw(cg, in: CGRect(x: 0, y: 0, width: targetWidth, height: targetHeight))
    if let scaled = context.makeImage() {
        cg = scaled
    }
    return cg
}

func recognize(_ path: String, maxSide: CGFloat) -> [String: Any] {
    guard let cg = loadImage(path, maxSide: maxSide) else {
        return ["path": path, "text": "", "chars": 0, "elapsed": 0.0, "ok": false, "error": "无法读取图片"]
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = true

    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    let started = Date()
    do {
        try handler.perform([request])
    } catch {
        return ["path": path, "text": "", "chars": 0, "elapsed": 0.0, "ok": false,
                "error": "识别失败: \(error.localizedDescription)"]
    }
    let elapsed = Date().timeIntervalSince(started)
    let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    let text = lines.joined(separator: "\n")
    return ["path": path, "text": text, "chars": text.count,
            "elapsed": elapsed, "ok": true]
}

// ---- 解析参数 ----
var maxSide = defaultMaxSide
var targets: [String] = []
var index = 1
let argv = CommandLine.arguments
while index < argv.count {
    let arg = argv[index]
    if arg == "--max-side", index + 1 < argv.count {
        maxSide = CGFloat(Double(argv[index + 1]) ?? Double(defaultMaxSide))
        index += 2
        continue
    }
    targets.append(arg)
    index += 1
}

guard !targets.isEmpty else {
    FileHandle.standardError.write("用法: kbocr [--max-side 1200] <图片路径>...\n".data(using: .utf8)!)
    exit(1)
}

var results: [[String: Any]] = []
for path in targets {
    results.append(recognize(path, maxSide: maxSide))
}

let data = try JSONSerialization.data(withJSONObject: results, options: [])
FileHandle.standardOutput.write(data)

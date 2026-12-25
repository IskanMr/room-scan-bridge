import Foundation
import SwiftUI
import UIKit
import RoomPlan
import ARKit
import CoreImage

final class RoomCaptureController: NSObject, ObservableObject, RoomCaptureViewDelegate, NSCoding {
    enum ScanPhase: Equatable {
        case unsupported
        case idle
        case scanning
        case processing
        case ready
        case uploading
        case error(String)
    }

    static let maxCornerPhotos = 6

    @Published var phase: ScanPhase = .idle
    @Published var statusText: String = "Ready to scan with LiDAR."
    @Published var cornerPhotoCount: Int = 0
    @Published var bundleURL: URL?
    @Published var bundleSizeBytes: Int = 0
    @Published var isShowingShareSheet: Bool = false

    let captureView: RoomCaptureView
    private let ciContext = CIContext(options: nil)
    private var cornerJPEGs: [Data] = []
    private var sessionTempDir: URL?

    override init() {
        self.captureView = RoomCaptureView(frame: .zero)
        super.init()

        if !RoomCaptureSession.isSupported {
            self.phase = .unsupported
            self.statusText = "This device does not support Apple RoomPlan LiDAR scanning."
        } else {
            self.captureView.delegate = self
            self.phase = .idle
            self.statusText = "Tap Start Scan and walk slowly around the room."
        }
    }

    required init?(coder: NSCoder) {
        self.captureView = RoomCaptureView(frame: .zero)
        super.init()
        self.captureView.delegate = self
    }

    func encode(with coder: NSCoder) {
        // Required by RoomCaptureViewDelegate (NSCoding); no persistent state saved.
    }

    deinit {
        wipeTempFilesSync()
    }

    func startScan() {
        guard RoomCaptureSession.isSupported else {
            phase = .unsupported
            statusText = "RoomPlan requires a LiDAR-equipped iPhone Pro or iPad Pro."
            return
        }
        wipeTempFiles()
        cornerJPEGs.removeAll()
        cornerPhotoCount = 0
        var config = RoomCaptureSession.Configuration()
        config.isCoachingEnabled = true
        captureView.captureSession.run(configuration: config)
        phase = .scanning
        statusText = "Scanning. Capture up to 6 corner photos, then tap Finish."
    }

    func finishScan() {
        guard phase == .scanning else { return }
        phase = .processing
        statusText = "Processing RoomPlan geometry on-device..."
        captureView.captureSession.stop()
    }

    /// Reads currentFrame synchronously inside autoreleasepool and converts straight to JPEG Data.
    /// Never retains an ARFrame or CVPixelBuffer reference.
    func captureCornerPhoto() {
        guard phase == .scanning else { return }
        guard cornerJPEGs.count < Self.maxCornerPhotos else {
            statusText = "Maximum of \(Self.maxCornerPhotos) corner photos reached."
            return
        }

        let jpegData: Data? = autoreleasepool {
            guard let frame = captureView.captureSession.arSession.currentFrame else {
                return nil
            }
            let pixelBuffer = frame.capturedImage
            let ciImage = CIImage(cvPixelBuffer: pixelBuffer).oriented(.right)
            guard let cgImage = ciContext.createCGImage(ciImage, from: ciImage.extent) else {
                return nil
            }
            let uiImage = resizeImage(UIImage(cgImage: cgImage), maxDimension: 1280)
            return uiImage.jpegData(compressionQuality: 0.65)
        }

        if let jpegData = jpegData {
            cornerJPEGs.append(jpegData)
            cornerPhotoCount = cornerJPEGs.count
            statusText = "Saved corner photo \(cornerPhotoCount)/\(Self.maxCornerPhotos) in memory."
        } else {
            statusText = "No camera frame available yet. Move slightly and try again."
        }
    }

    private func resizeImage(_ image: UIImage, maxDimension: CGFloat) -> UIImage {
        let size = image.size
        let longest = max(size.width, size.height)
        guard longest > maxDimension, longest > 0 else { return image }
        let scale = maxDimension / longest
        let targetSize = CGSize(width: floor(size.width * scale), height: floor(size.height * scale))
        let renderer = UIGraphicsImageRenderer(size: targetSize)
        return renderer.image { _ in
            image.draw(in: CGRect(origin: .zero, size: targetSize))
        }
    }

    // MARK: - RoomCaptureViewDelegate

    func captureView(shouldPresent roomDataForProcessing: CapturedRoomData, error: Error?) -> Bool {
        if let error = error {
            DispatchQueue.main.async {
                self.phase = .error("Scan error: \(error.localizedDescription)")
                self.statusText = "Scan failed: \(error.localizedDescription)"
            }
            return false
        }
        return true
    }

    func captureView(didPresent processedResult: CapturedRoom, error: Error?) {
        if let error = error {
            DispatchQueue.main.async {
                self.phase = .error("Processing error: \(error.localizedDescription)")
                self.statusText = "Processing failed: \(error.localizedDescription)"
            }
            return
        }

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.exportBundle(room: processedResult)
        }
    }

    // MARK: - Export and Temp Cleanup

    private func exportBundle(room: CapturedRoom) {
        let fm = FileManager.default
        let tempDir = fm.temporaryDirectory.appendingPathComponent("RoomScanBridge-\(UUID().uuidString)", isDirectory: true)

        do {
            try fm.createDirectory(at: tempDir, withIntermediateDirectories: true)

            let encoder = JSONEncoder()
            encoder.outputFormatting = [.sortedKeys]
            let roomJSON = try encoder.encode(room)

            let parametricURL = tempDir.appendingPathComponent("room_parametric.usdz")
            try room.export(to: parametricURL, exportOptions: .parametric)
            let parametricData = try Data(contentsOf: parametricURL)

            let meshURL = tempDir.appendingPathComponent("room_mesh.usdz")
            try room.export(to: meshURL, exportOptions: .mesh)
            let meshData = try Data(contentsOf: meshURL)

            var entries: [ZipWriter.Entry] = [
                ZipWriter.Entry(name: "captured_room.json", data: roomJSON),
                ZipWriter.Entry(name: "room_parametric.usdz", data: parametricData),
                ZipWriter.Entry(name: "room_mesh.usdz", data: meshData),
            ]

            for (idx, jpg) in cornerJPEGs.enumerated() {
                entries.append(ZipWriter.Entry(name: String(format: "corner_%02d.jpg", idx + 1), data: jpg))
            }

            let zipData = try ZipWriter.createStoreZip(entries: entries)
            let zipURL = tempDir.appendingPathComponent("room_scan_bundle.zip")
            try zipData.write(to: zipURL, options: .atomic)

            // Remove intermediate USDZ files right away; keep only the single zip until shared/uploaded.
            try? fm.removeItem(at: parametricURL)
            try? fm.removeItem(at: meshURL)

            DispatchQueue.main.async {
                self.sessionTempDir = tempDir
                self.bundleURL = zipURL
                self.bundleSizeBytes = zipData.count
                self.cornerJPEGs.removeAll()
                self.phase = .ready
                let mb = Double(zipData.count) / (1024.0 * 1024.0)
                self.statusText = String(format: "Bundle ready (%.2f MB, %d files). Share or upload to PC.", mb, entries.count)
            }
        } catch {
            try? fm.removeItem(at: tempDir)
            DispatchQueue.main.async {
                self.phase = .error("Export error: \(error.localizedDescription)")
                self.statusText = "Export failed: \(error.localizedDescription)"
            }
        }
    }

    func uploadToPC(urlString: String, token: String) {
        guard let zipURL = bundleURL else { return }
        let trimmedURL = urlString.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedToken = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let targetURL = URL(string: trimmedURL),
              let scheme = targetURL.scheme?.lowercased(),
              scheme == "http" || scheme == "https" else {
            statusText = "Enter a valid http:// or https:// receiver URL."
            return
        }
        guard !trimmedToken.isEmpty else {
            statusText = "Enter the one-time token printed by receive_scan.py."
            return
        }

        phase = .uploading
        statusText = "Uploading scan bundle..."

        var request = URLRequest(url: targetURL)
        request.httpMethod = "POST"
        request.timeoutInterval = 60
        request.setValue("application/zip", forHTTPHeaderField: "Content-Type")
        request.setValue(trimmedToken, forHTTPHeaderField: "X-Scan-Token")

        let task = URLSession.shared.uploadTask(with: request, fromFile: zipURL) { [weak self] _, response, error in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if let error = error {
                    self.phase = .ready
                    self.statusText = "Upload failed: \(error.localizedDescription)"
                    return
                }
                let code = (response as? HTTPURLResponse)?.statusCode ?? 0
                if code == 200 {
                    self.wipeTempFiles()
                    self.statusText = "Uploaded and cleared temporary scan files."
                } else {
                    self.phase = .ready
                    self.statusText = "Receiver rejected upload (HTTP \(code)). Check URL and token."
                }
            }
        }
        task.resume()
    }

    func wipeTempFiles() {
        wipeTempFilesSync()
        cornerJPEGs.removeAll()
        cornerPhotoCount = 0
        bundleURL = nil
        bundleSizeBytes = 0
        if RoomCaptureSession.isSupported {
            phase = .idle
            statusText = "Temporary files wiped. Ready for a new scan."
        }
    }

    private func wipeTempFilesSync() {
        if let dir = sessionTempDir {
            try? FileManager.default.removeItem(at: dir)
            sessionTempDir = nil
        }
    }
}

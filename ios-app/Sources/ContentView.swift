import SwiftUI
import UIKit
import RoomPlan

struct RoomCaptureViewRepresentable: UIViewRepresentable {
    let captureView: RoomCaptureView

    func makeUIView(context: Context) -> RoomCaptureView {
        captureView
    }

    func updateUIView(_ uiView: RoomCaptureView, context: Context) {
        // Managed directly by RoomCaptureController.
    }
}

struct ShareSheet: UIViewControllerRepresentable {
    let items: [Any]
    let onComplete: (Bool) -> Void

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let controller = UIActivityViewController(activityItems: items, applicationActivities: nil)
        controller.completionWithItemsHandler = { _, completed, _, _ in
            onComplete(completed)
        }
        return controller
    }

    func updateUIViewController(_ uiViewController: UIActivityViewController, context: Context) {}
}

struct ContentView: View {
    @StateObject private var controller = RoomCaptureController()
    @Environment(\.scenePhase) private var scenePhase

    @State private var receiverURL: String = ""
    @State private var receiverToken: String = ""
    @State private var showUploadPanel: Bool = false

    var body: some View {
        VStack(spacing: 12) {
            ZStack {
                if controller.phase == .unsupported {
                    Color(.secondarySystemBackground)
                    Text("LiDAR RoomPlan is not supported on this device.")
                        .multilineTextAlignment(.center)
                        .padding()
                } else {
                    RoomCaptureViewRepresentable(captureView: controller.captureView)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            Text(controller.statusText)
                .font(.footnote)
                .foregroundColor(.primary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
                .padding(.horizontal, 8)

            controlsSection
        }
        .padding()
        .sheet(isPresented: $controller.isShowingShareSheet) {
            if let url = controller.bundleURL {
                ShareSheet(items: [url]) { completed in
                    if completed {
                        controller.wipeTempFiles()
                    }
                }
            }
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .background {
                controller.wipeTempFiles()
            }
        }
    }

    @ViewBuilder
    private var controlsSection: some View {
        switch controller.phase {
        case .unsupported:
            EmptyView()

        case .idle, .error:
            Button("Start Scan") {
                controller.startScan()
            }
            .buttonStyle(.borderedProminent)
            .frame(maxWidth: .infinity)

        case .scanning:
            HStack(spacing: 10) {
                Button("Corner Photo (\(controller.cornerPhotoCount)/\(RoomCaptureController.maxCornerPhotos))") {
                    controller.captureCornerPhoto()
                }
                .buttonStyle(.bordered)
                .disabled(controller.cornerPhotoCount >= RoomCaptureController.maxCornerPhotos)

                Button("Finish Scan") {
                    controller.finishScan()
                }
                .buttonStyle(.borderedProminent)
            }

        case .processing, .uploading:
            ProgressView()
                .padding(.vertical, 6)

        case .ready:
            VStack(spacing: 10) {
                HStack(spacing: 10) {
                    Button("Share Bundle") {
                        controller.isShowingShareSheet = true
                    }
                    .buttonStyle(.borderedProminent)

                    Button(showUploadPanel ? "Hide LAN" : "Send to PC") {
                        showUploadPanel.toggle()
                    }
                    .buttonStyle(.bordered)

                    Button("Wipe") {
                        controller.wipeTempFiles()
                    }
                    .buttonStyle(.bordered)
                }

                if showUploadPanel {
                    VStack(spacing: 8) {
                        TextField("http://192.168.x.x:8765/upload", text: $receiverURL)
                            .textFieldStyle(.roundedBorder)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)

                        SecureField("One-time token from receive_scan.py", text: $receiverToken)
                            .textFieldStyle(.roundedBorder)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()

                        Button("Upload Now") {
                            controller.uploadToPC(urlString: receiverURL, token: receiverToken)
                        }
                        .buttonStyle(.borderedProminent)
                        .frame(maxWidth: .infinity)
                    }
                    .padding(10)
                    .background(Color(.secondarySystemBackground))
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                }
            }
        }
    }
}

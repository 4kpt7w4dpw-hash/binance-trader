import SwiftUI
import WebKit

/// Hiện giao diện của bot. Khi không tới được server thì báo lỗi và cho thử lại.
struct BotScreen: View {
    let bot: BotLink
    @State private var failure: String?
    @State private var attempt = 0
    @State private var loaded = false
    @State private var splashFinished = false

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            BotPage(bot: bot, failure: $failure, loaded: $loaded).id(attempt).ignoresSafeArea()
            if (!loaded || !splashFinished) && failure == nil {
                Splash()
                    .task {
                        try? await Task.sleep(for: .milliseconds(1800))
                        if !Task.isCancelled { splashFinished = true }
                    }
                    .transition(.opacity)
            }
            if let failure {
                VStack(spacing: 14) {
                    Image(systemName: "wifi.exclamationmark").font(.system(size: 40)).foregroundStyle(.secondary)
                    Text("Chưa kết nối được với bot").font(.title3.bold())
                    Text(failure).foregroundStyle(.secondary)
                    Button("Thử lại") { self.failure = nil; loaded = false; splashFinished = false; attempt += 1 }.buttonStyle(PillStyle())
                }
                .multilineTextAlignment(.center).padding(28)
                .frame(maxWidth: .infinity, maxHeight: .infinity).background(.black)
            }
        }
        .animation(.easeOut(duration: 0.25), value: loaded && splashFinished)
    }
}

/// Quét dải trong suốt qua logo một lần, cùng nhịp với logo-sweep trong phone.css.
private struct Splash: View {
    @Environment(\.accessibilityReduceMotion) private var calm
    @State private var started = false

    var body: some View {
        Image("Logo").resizable().frame(width: 88, height: 88).clipShape(.rect(cornerRadius: 20))
            .mask {
                LinearGradient(stops: [
                    .init(color: .white, location: 0.30), .init(color: .clear, location: 0.35),
                    .init(color: .clear, location: 0.65), .init(color: .white, location: 0.70)
                ], startPoint: .leading, endPoint: .trailing)
                .frame(width: 88 * 3.4)
                .keyframeAnimator(initialValue: CGFloat(-1.2), trigger: started) { [calm] mask, x in
                    mask.offset(x: calm ? 88 * 1.2 : 88 * x)
                } keyframes: { _ in
                    LinearKeyframe(-1.2, duration: 0.12)
                    CubicKeyframe(0, duration: 0.48, startVelocity: 0, endVelocity: 0)
                    LinearKeyframe(0, duration: 0.09)
                    CubicKeyframe(1.2, duration: 0.81, startVelocity: 0, endVelocity: 0)
                }
                .frame(width: 88, height: 88)
            }
            .onAppear { started = true }
            .frame(maxWidth: .infinity, maxHeight: .infinity).background(.black).ignoresSafeArea()
            .accessibilityLabel("Đang kết nối với bot")
    }
}

private struct BotPage: UIViewRepresentable {
    let bot: BotLink
    @Binding var failure: String?
    @Binding var loaded: Bool

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(context.coordinator, name: "bot")
        // Chỉ lần mở đầu có Splash của iOS. Khi kéo để tải lại, trang tự chạy hiệu ứng.
        config.userContentController.addUserScript(WKUserScript(
            source: "window.nativeSplash = true", injectionTime: .atDocumentStart, forMainFrameOnly: true
        ))
        let page = WKWebView(frame: .zero, configuration: config)
        page.navigationDelegate = context.coordinator
        page.isOpaque = false
        page.backgroundColor = .black
        page.scrollView.contentInsetAdjustmentBehavior = .never
        page.scrollView.showsHorizontalScrollIndicator = false
        // Kéo xuống để tải lại giao diện, ví dụ sau khi sửa file giao diện.
        let refresh = UIRefreshControl()
        refresh.tintColor = .gray
        refresh.addAction(UIAction { [weak page] _ in page?.load(request(bot)) }, for: .valueChanged)
        page.scrollView.refreshControl = refresh
        page.load(request(bot))
        return page
    }

    func updateUIView(_ page: WKWebView, context: Context) {}

    static func dismantleUIView(_ page: WKWebView, coordinator: Coordinator) {
        page.configuration.userContentController.removeScriptMessageHandler(forName: "bot")
    }

    private func request(_ bot: BotLink) -> URLRequest {
        // Thêm giờ vào địa chỉ, nếu không iOS thấy chỉ khác phần sau dấu # và sẽ không tải lại.
        let url = bot.url.absoluteString.replacingOccurrences(of: "/#", with: "/?t=\(Int(Date().timeIntervalSince1970))#")
        return URLRequest(url: URL(string: url) ?? bot.url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
        let parent: BotPage
        init(_ parent: BotPage) { self.parent = parent }

        /// Trang báo khóa truy cập không còn đúng, hoặc báo số của thông báo mới nhất đã hiện.
        func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
            if message.body as? String == "unpaired" {
                parent.failure = "Khóa truy cập không còn đúng. Trên máy Mac, chạy lại ./ios/connect.sh rồi build lại app."
            }
            if let seen = (message.body as? [String: Any])?["seen"] as? Int { Notices.seen = seen }
        }

        /// Chỉ mở trang của đúng server đã cấu hình.
        func webView(_ page: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            let to = action.request.url
            return to?.host()?.lowercased() == parent.bot.url.host()?.lowercased() && to?.port == parent.bot.url.port ? .allow : .cancel
        }

        func webView(_ page: WKWebView, respondTo challenge: URLAuthenticationChallenge) async -> (URLSession.AuthChallengeDisposition, URLCredential?) {
            guard let answer = parent.bot.trust(challenge) else { return (.performDefaultHandling, nil) }
            if answer.1 == nil {
                parent.failure = "Máy trả lời không phải server của bạn. Nếu vừa cài lại server, chạy lại ./ios/connect.sh rồi build lại app."
            }
            return answer
        }

        func webView(_ page: WKWebView, didFinish navigation: WKNavigation!) {
            page.configuration.userContentController.removeAllUserScripts()
            page.scrollView.refreshControl?.endRefreshing()
            parent.loaded = true
        }
        func webView(_ page: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { fail(page, error) }
        func webView(_ page: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { fail(page, error) }
        func webViewWebContentProcessDidTerminate(_ page: WKWebView) { page.load(parent.request(parent.bot)) }

        private func fail(_ page: WKWebView, _ error: Error) {
            page.scrollView.refreshControl?.endRefreshing()
            if (error as NSError).code != NSURLErrorCancelled {
                parent.failure = "Kiểm tra mạng của iPhone và server. (\(error.localizedDescription))"
            }
        }
    }
}

struct PillStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.body.weight(.semibold)).foregroundStyle(.black)
            .frame(maxWidth: .infinity, minHeight: 48)
            .background(.white.opacity(configuration.isPressed ? 0.7 : 1), in: .capsule)
    }
}

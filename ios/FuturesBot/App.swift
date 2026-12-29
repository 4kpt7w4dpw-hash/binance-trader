// App iPhone của bot. App mở thẳng tới server ghi trong Server.swift và hiện giao diện do bot cung cấp
// (app/static/phone.html, phone.css, phone.js), nên sửa giao diện không cần build lại app.
import CryptoKit
import SwiftUI

@main
struct FuturesBotApp: App {
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Group {
                if let bot = BotLink(serverLink) {
                    BotScreen(bot: bot)
                } else {
                    ContentUnavailableView("Chưa có địa chỉ server", systemImage: "server.rack",
                                           description: Text("Trên máy Mac, chạy ./ios/connect.sh rồi build lại app."))
                }
            }
            .preferredColorScheme(.dark)
            .tint(.white)
            .task { await Notices.askPermission() }
        }
        .onChange(of: phase) {
            if phase == .active { Notices.clear() }
            if phase == .background { Notices.schedule() }
        }
        .backgroundTask(.appRefresh(Notices.task)) { await Notices.check() }
    }
}

/// Địa chỉ server: https://TÊN MIỀN/#k=KHÓA TRUY CẬP, hoặc https://IP:8789/#k=KHÓA&c=DẤU VÂN TAY CHỨNG CHỈ
struct BotLink {
    let url: URL
    let fingerprint: String? // nil: chứng chỉ công khai của tên miền, iOS tự kiểm tra

    init?(_ text: String) {
        guard let url = URL(string: text), url.scheme == "https", url.host() != nil,
              let items = URLComponents(string: "?" + (url.fragment() ?? ""))?.queryItems,
              items.contains(where: { $0.name == "k" && ($0.value?.count ?? 0) > 20 }) else { return nil }
        let mark = items.first(where: { $0.name == "c" })?.value
        guard mark == nil || mark?.count == 43 else { return nil }
        self.url = url
        fingerprint = mark
    }

    /// Chứng chỉ của server do bot tự ký, nên chỉ tin khi dấu vân tay trùng với Server.swift.
    /// Trả về nil khi không phải việc của ta (nơi khác, hoặc server có tên miền): để iOS kiểm tra như bình thường.
    func trust(_ challenge: URLAuthenticationChallenge) -> (URLSession.AuthChallengeDisposition, URLCredential?)? {
        guard let fingerprint, challenge.protectionSpace.host.lowercased() == url.host()?.lowercased() else { return nil }
        guard let trust = challenge.protectionSpace.serverTrust,
              let cert = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first else { return (.cancelAuthenticationChallenge, nil) }
        let mark = Data(SHA256.hash(data: SecCertificateCopyData(cert) as Data)).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        return mark == fingerprint ? (.useCredential, URLCredential(trust: trust)) : (.cancelAuthenticationChallenge, nil)
    }
}

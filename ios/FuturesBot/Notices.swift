import BackgroundTasks
import UserNotifications

/// Thông báo của iPhone khi app không mở. Thỉnh thoảng iOS đánh thức app để hỏi bot có gì mới, rồi app tự hiện thông báo.
/// iOS quyết định lúc đánh thức nên có thể trễ. Báo tức thì cần push của Apple, chỉ có với tài khoản lập trình trả phí.
enum Notices {
    static let task = "com.anhtv.futuresbot.refresh" // phải trùng với Info.plist

    /// Số của thông báo mới nhất đã hiện, để không báo lại. nil: app chưa mở lần nào.
    static var seen: Int? {
        get { UserDefaults.standard.object(forKey: "seen") as? Int }
        set { UserDefaults.standard.set(newValue, forKey: "seen") }
    }

    static func askPermission() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
    }

    static func clear() {
        UNUserNotificationCenter.current().removeAllDeliveredNotifications()
        UNUserNotificationCenter.current().setBadgeCount(0)
    }

    static func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: task)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 5 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }

    private struct Notice: Decodable { let id: Int, title: String, msg: String }
    private struct Reply: Decodable { let notices: [Notice] }

    static func check() async {
        schedule() // đặt lịch cho lần sau trước, phòng khi lần này lỗi
        guard let bot = BotLink(serverLink), let seen,
              let key = URLComponents(string: "?" + (bot.url.fragment() ?? ""))?.queryItems?.first(where: { $0.name == "k" })?.value,
              let url = URL(string: "/api/notices?after=\(seen)", relativeTo: bot.url) else { return }
        var request = URLRequest(url: url, timeoutInterval: 15)
        request.setValue(key, forHTTPHeaderField: "X-Key")
        // Info.plist mở ngoại lệ cho địa chỉ IP, vì iOS mặc định chặn chứng chỉ tự ký ở đây. Pinned vẫn chỉ nhận đúng dấu vân tay.
        let session = URLSession(configuration: .ephemeral, delegate: Pinned(bot: bot), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        guard let (data, _) = try? await session.data(for: request),
              let fresh = try? JSONDecoder().decode(Reply.self, from: data).notices, let newest = fresh.first else { return }
        let center = UNUserNotificationCenter.current()
        // Nhiều quá thì chỉ hiện 5 cái mới nhất, theo thứ tự cũ trước mới sau.
        for notice in fresh.prefix(5).reversed() {
            let content = UNMutableNotificationContent()
            content.title = notice.title
            content.body = notice.msg
            content.sound = .default
            try? await center.add(UNNotificationRequest(identifier: "bot-\(notice.id)", content: content, trigger: nil))
        }
        let waiting = await center.deliveredNotifications().count
        try? await center.setBadgeCount(max(waiting, fresh.count))
        self.seen = newest.id
    }

    private final class Pinned: NSObject, URLSessionDelegate {
        let bot: BotLink
        init(bot: BotLink) { self.bot = bot }
        func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge) async -> (URLSession.AuthChallengeDisposition, URLCredential?) {
            bot.trust(challenge) ?? (.performDefaultHandling, nil)
        }
    }
}

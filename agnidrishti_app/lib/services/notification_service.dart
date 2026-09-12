import 'package:flutter_local_notifications/flutter_local_notifications.dart';
// Firebase initialization is intentionally not automatic: add platform Firebase files first.
// import 'package:firebase_core/firebase_core.dart';
// import 'package:firebase_messaging/firebase_messaging.dart';

class NotificationService {
  final plugin = FlutterLocalNotificationsPlugin();

  Future<void> initialize() async {
    const settings = AndroidInitializationSettings('@mipmap/ic_launcher');
    await plugin.initialize(const InitializationSettings(android: settings));
    // await Firebase.initializeApp();
    // FirebaseMessaging.onMessage.listen((message) => show(message.notification?.title, message.notification?.body));
  }

  Future<void> show(String? title, String? body) => plugin.show(
        DateTime.now().millisecondsSinceEpoch ~/ 1000,
        title ?? 'AgniDrishti alert',
        body,
        const NotificationDetails(
          android: AndroidNotificationDetails('alerts', 'Alerts', importance: Importance.high, priority: Priority.high),
        ),
      );
}

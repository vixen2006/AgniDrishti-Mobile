import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'providers/app_provider.dart';
import 'services/notification_service.dart';
import 'screens/login_screen.dart';
import 'screens/home_screen.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(ChangeNotifierProvider(create: (_) => AppProvider()..restore(), child: const AgniApp()));
}

class AgniApp extends StatefulWidget {
  const AgniApp({super.key});
  @override State<AgniApp> createState() => _AgniAppState();
}
class _AgniAppState extends State<AgniApp> {
  @override void initState() { super.initState(); NotificationService().initialize(); }
  @override Widget build(BuildContext context) => MaterialApp(
    title: 'AgniDrishti', debugShowCheckedModeBanner: false,
    theme: ThemeData(colorScheme: ColorScheme.fromSeed(seedColor: Colors.deepOrange), useMaterial3: true),
    home: Consumer<AppProvider>(builder: (_, app, __) => app.loggedIn ? const HomeScreen() : const LoginScreen()),
  );
}

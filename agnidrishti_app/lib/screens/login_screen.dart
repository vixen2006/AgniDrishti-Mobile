import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../providers/app_provider.dart';

class LoginScreen extends StatefulWidget { const LoginScreen({super.key}); @override State<LoginScreen> createState() => _LoginScreenState(); }
class _LoginScreenState extends State<LoginScreen> {
  final url = TextEditingController(text: const String.fromEnvironment('API_BASE_URL', defaultValue: 'http://10.0.2.2:8000'));
  final name = TextEditingController(), token = TextEditingController();
  bool busy = false;
  @override Widget build(BuildContext context) => Scaffold(body: Center(child: SingleChildScrollView(
    padding: const EdgeInsets.all(28), child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 460), child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Icon(Icons.local_fire_department, size: 64, color: Colors.deepOrange),
        Text('AgniDrishti', style: Theme.of(context).textTheme.headlineLarge?.copyWith(fontWeight: FontWeight.bold)),
        const Text('Operational fire alert intelligence'), const SizedBox(height: 32),
        TextField(controller: url, decoration: const InputDecoration(labelText: 'API base URL', prefixIcon: Icon(Icons.link))),
        TextField(controller: name, decoration: const InputDecoration(labelText: 'Operator name', prefixIcon: Icon(Icons.person))),
        TextField(controller: token, obscureText: true, decoration: const InputDecoration(labelText: 'Write token (optional)', prefixIcon: Icon(Icons.key))),
        const SizedBox(height: 20), FilledButton(onPressed: busy ? null : () async {
          setState(() => busy = true); await context.read<AppProvider>().login(url.text, name.text, token.text); if (mounted) setState(() => busy = false);
        }, child: Text(busy ? 'Connecting…' : 'Connect')),
      ],
    )),
  )));
}

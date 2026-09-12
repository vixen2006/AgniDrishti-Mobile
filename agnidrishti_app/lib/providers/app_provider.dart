import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import '../models/alert.dart';
import '../services/api_service.dart';

class AppProvider extends ChangeNotifier {
  final storage = const FlutterSecureStorage();
  ApiService? api;
  List<Alert> alerts = [];
  Map<String, dynamic>? summary;
  bool loading = false;
  String? error, displayName;
  String severityFilter = 'all', stateFilter = 'all';
  Alert? selected;

  bool get loggedIn => api != null;

  Future<void> restore() async {
    final url = await storage.read(key: 'api_url');
    if (url != null && url.isNotEmpty) {
      displayName = await storage.read(key: 'display_name') ?? 'Operator';
      api = ApiService(url, token: await storage.read(key: 'write_token'));
      await refresh();
    }
  }

  Future<void> login(String url, String name, String token) async {
    final normalized = url.trim().replaceFirst(RegExp(r'/$'), '');
    await storage.write(key: 'api_url', value: normalized);
    await storage.write(key: 'display_name', value: name.trim().isEmpty ? 'Operator' : name.trim());
    if (token.isNotEmpty) {
      await storage.write(key: 'write_token', value: token);
    } else {
      await storage.delete(key: 'write_token');
    }
    api = ApiService(normalized, token: token);
    displayName = name.trim().isEmpty ? 'Operator' : name.trim();
    notifyListeners();
    await refresh();
  }

  Future<void> logout() async {
    await storage.deleteAll();
    api = null; alerts = []; selected = null; notifyListeners();
  }

  List<Alert> get filtered => alerts.where((a) {
        final severity = severityFilter == 'all' || a.severity.toLowerCase() == severityFilter;
        final state = stateFilter == 'all' || (a.state ?? 'unknown').toLowerCase() == stateFilter;
        return severity && state;
      }).toList();

  List<String> get states {
    final values = {
      for (final alert in alerts) alert.state ?? 'unknown',
    }..removeWhere((state) => state.isEmpty);
    final sorted = values.toList()..sort();
    return ['all', ...sorted];
  }

  Future<void> refresh() async {
    if (api == null) return;
    loading = true; error = null; notifyListeners();
    try {
      final data = await api!.fetchAlerts();
      alerts = ApiService.parseAlerts(data);
      summary = data['summary'] is Map ? Map<String, dynamic>.from(data['summary']) : null;
    } catch (e) { error = e.toString(); }
    loading = false; notifyListeners();
  }

  Future<Alert?> loadDetail(Alert alert) async {
    try {
      final data = await api!.fetchAlert(alert.key);
      selected = Alert.fromJson(data); notifyListeners(); return selected;
    } catch (e) { error = e.toString(); notifyListeners(); return null; }
  }

  Future<bool> updateStatus(Alert alert, String status, String note) async {
    try {
      await api!.updateStatus(alert.key, status, note, displayName ?? 'Operator');
      await refresh(); return true;
    } catch (e) { error = e.toString(); notifyListeners(); return false; }
  }
}

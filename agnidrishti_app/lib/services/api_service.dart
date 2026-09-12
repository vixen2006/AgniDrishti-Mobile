import 'dart:convert';
import 'package:http/http.dart' as http;
import '../models/alert.dart';

class ApiService {
  ApiService(this.baseUrl, {this.token});
  final String baseUrl;
  final String? token;

  Uri _uri(String path, [Map<String, String>? query]) =>
      Uri.parse('${baseUrl.replaceFirst(RegExp(r'/$'), '')}$path').replace(queryParameters: query);

  Map<String, String> get _headers => {
        if (token != null && token!.isNotEmpty) 'X-Agni-Token': token!,
      };

  Future<Map<String, dynamic>> _get(Uri uri) async {
    final response = await http.get(uri, headers: _headers);
    if (response.statusCode >= 400) throw Exception('API request failed (${response.statusCode})');
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> fetchAlerts() => _get(_uri('/api/alerts2', {'tier': 'all', 'status': 'all'}));

  Future<Map<String, dynamic>> fetchAlert(String key) => _get(_uri('/api/alerts2/${Uri.encodeComponent(key)}'));

  Future<void> updateStatus(String key, String status, String note, String by) async {
    final headers = {'Content-Type': 'application/json', ..._headers};
    final response = await http.post(_uri('/api/alerts2/${Uri.encodeComponent(key)}/status'),
        headers: headers, body: jsonEncode({'status': status, 'note': note, 'by': by}));
    if (response.statusCode >= 400) throw Exception('Status update failed (${response.statusCode})');
  }

  static List<Alert> parseAlerts(Map<String, dynamic> json) =>
      (json['alerts'] as List? ?? []).whereType<Map>().map((e) => Alert.fromJson(Map<String, dynamic>.from(e))).toList();
}

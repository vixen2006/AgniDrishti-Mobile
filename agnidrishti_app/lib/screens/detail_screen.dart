import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:intl/intl.dart';
import '../providers/app_provider.dart';
import '../models/alert.dart';

class DetailScreen extends StatelessWidget {
  const DetailScreen({super.key});
  @override Widget build(BuildContext context) => Consumer<AppProvider>(builder: (_, app, __) {
    final a = app.selected!; return Scaffold(appBar: AppBar(title: Text('Alert ${a.key}')), body: ListView(padding: const EdgeInsets.all(16), children: [
      Text(a.severity.toUpperCase(), style: Theme.of(context).textTheme.headlineSmall?.copyWith(color: Colors.deepOrange, fontWeight: FontWeight.bold)),
      Text('${a.status}  •  ${a.tier}  •  ${a.lat.toStringAsFixed(5)}, ${a.lon.toStringAsFixed(5)}'),
      const SizedBox(height: 18), _section('Detected', _dates(a)),
      _section('Observations', '${a.nDetections} detections | max FRP ${a.maxFrp?.toStringAsFixed(1) ?? '—'} | ${a.satellites.join(', ')}'),
      _section('Location', '${a.state ?? 'Unknown'}${a.district == null ? '' : ' / ${a.district}'}\nNearest source: ${a.nearestSourceName ?? '—'} (${a.nearestSourceKm?.toStringAsFixed(1) ?? '—'} km)'),
      if (a.reasons.isNotEmpty) _section('Why this alert', a.reasons.join('\n• ')),
      const SizedBox(height: 20), Row(children: [Expanded(child: FilledButton.icon(onPressed: () => _change(context, 'acknowledged'), icon: const Icon(Icons.visibility), label: const Text('Mark reviewed'))), const SizedBox(width: 12), Expanded(child: OutlinedButton.icon(onPressed: () => _change(context, 'verified'), icon: const Icon(Icons.warning_amber), label: const Text('Escalate')))]),
      const SizedBox(height: 8), TextButton(onPressed: () => _change(context, 'dismissed'), child: const Text('Dismiss alert')),
    ]); });
  static Widget _section(String title, String body) => Padding(padding: const EdgeInsets.only(bottom: 16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(title, style: const TextStyle(fontWeight: FontWeight.bold)), const SizedBox(height: 4), Text(body)]));
  static String _dates(Alert a) {
    final format = DateFormat.yMMMd().add_Hm();
    return 'First seen: ${a.firstSeen == null ? '—' : format.format(a.firstSeen!.toLocal())}\n'
        'Last seen: ${a.lastSeen == null ? '—' : format.format(a.lastSeen!.toLocal())}';
  }
  static Future<void> _change(BuildContext context, String status) async { final note = TextEditingController(); final ok = await showDialog<bool>(context: context, builder: (_) => AlertDialog(title: Text('$status alert'), content: TextField(controller: note, maxLines: 3, decoration: const InputDecoration(labelText: 'Note (optional)')), actions: [TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')), FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Save'))])); if (ok == true && context.mounted) { final app = context.read<AppProvider>(); if (await app.updateStatus(app.selected!, status, note.text) && context.mounted) Navigator.pop(context); } }
}

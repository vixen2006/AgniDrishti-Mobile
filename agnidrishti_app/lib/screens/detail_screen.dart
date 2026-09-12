import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import '../models/alert.dart';
import '../providers/app_provider.dart';

class DetailScreen extends StatelessWidget {
  const DetailScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Consumer<AppProvider>(
      builder: (_, app, __) {
        final alert = app.selected!;
        return Scaffold(
          appBar: AppBar(title: Text('Alert ${alert.key}')),
          body: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Text(
                alert.severity.toUpperCase(),
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                      color: Colors.deepOrange,
                      fontWeight: FontWeight.bold,
                    ),
              ),
              Text(
                '${alert.status}  •  ${alert.tier}  •  '
                '${alert.lat.toStringAsFixed(5)}, ${alert.lon.toStringAsFixed(5)}',
              ),
              const SizedBox(height: 18),
              _section('Detected', _dates(alert)),
              _section(
                'Observations',
                '${alert.nDetections} detections | '
                'max FRP ${alert.maxFrp?.toStringAsFixed(1) ?? '—'} | '
                '${alert.satellites.join(', ')}',
              ),
              _section(
                'Location',
                '${alert.state ?? 'Unknown'}'
                '${alert.district == null ? '' : ' / ${alert.district}'}\n'
                'Nearest source: ${alert.nearestSourceName ?? '—'} '
                '(${alert.nearestSourceKm?.toStringAsFixed(1) ?? '—'} km)',
              ),
              if (alert.reasons.isNotEmpty)
                _section('Why this alert', alert.reasons.join('\n• ')),
              const SizedBox(height: 20),
              Row(
                children: [
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: () => _change(context, 'acknowledged'),
                      icon: const Icon(Icons.visibility),
                      label: const Text('Mark reviewed'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () => _change(context, 'verified'),
                      icon: const Icon(Icons.warning_amber),
                      label: const Text('Escalate'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              TextButton(
                onPressed: () => _change(context, 'dismissed'),
                child: const Text('Dismiss alert'),
              ),
            ],
          ),
        );
      },
    );
  }

  static Widget _section(String title, String body) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 4),
          Text(body),
        ],
      ),
    );
  }

  static String _dates(Alert alert) {
    final format = DateFormat.yMMMd().add_Hm();
    return 'First seen: ${alert.firstSeen == null ? '—' : format.format(alert.firstSeen!.toLocal())}\n'
        'Last seen: ${alert.lastSeen == null ? '—' : format.format(alert.lastSeen!.toLocal())}';
  }

  static Future<void> _change(BuildContext context, String status) async {
    final note = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text('$status alert'),
        content: TextField(
          controller: note,
          maxLines: 3,
          decoration: const InputDecoration(labelText: 'Note (optional)'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (confirmed == true && context.mounted) {
      final app = context.read<AppProvider>();
      if (await app.updateStatus(app.selected!, status, note.text) && context.mounted) {
        Navigator.pop(context);
      }
    }
  }
}

import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';
import '../providers/app_provider.dart';
import 'detail_screen.dart';

class MapScreen extends StatelessWidget {
  const MapScreen({super.key});
  @override Widget build(BuildContext context) => Consumer<AppProvider>(builder: (_, app, __) => Stack(
    children: [
      FlutterMap(
        options: MapOptions(initialCenter: app.filtered.isEmpty ? const LatLng(20.5, 78.9) : LatLng(app.filtered.first.lat, app.filtered.first.lon), initialZoom: 5.2),
        children: [
          TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'org.agnidrishti.app'),
          MarkerLayer(markers: app.filtered.map((a) => Marker(point: LatLng(a.lat, a.lon), width: 44, height: 44, child: GestureDetector(onTap: () async { await app.loadDetail(a); if (context.mounted) showModalBottomSheet(context: context, builder: (_) => const _MapSheet()); }, child: Icon(Icons.location_on, color: a.severity == 'critical' ? Colors.red : Colors.deepOrange, size: 40)))).toList()),
        ],
      ),
      Positioned(left: 12, right: 12, bottom: 16, child: Card(child: Padding(padding: const EdgeInsets.all(12), child: Row(mainAxisAlignment: MainAxisAlignment.spaceAround, children: [
        _metric('Visible', '${app.filtered.length}'), _metric('Critical', '${app.filtered.where((a) => a.severity == 'critical').length}'), _metric('Open', '${app.filtered.where((a) => a.status == 'new' || a.status == 'acknowledged').length}'),
      ])))),
    ],
  ));
  static Widget _metric(String label, String value) => Column(children: [Text(value, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18)), Text(label)]);
}
class _MapSheet extends StatelessWidget { const _MapSheet();
  @override Widget build(BuildContext context) { final a = context.read<AppProvider>().selected!; return SafeArea(child: Padding(padding: const EdgeInsets.all(20), child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [Text(a.severity.toUpperCase(), style: Theme.of(context).textTheme.titleLarge), Text('${a.state ?? 'Unknown'} • ${a.status}'), Text('${a.lat.toStringAsFixed(4)}, ${a.lon.toStringAsFixed(4)}'), const SizedBox(height: 12), FilledButton(onPressed: () { Navigator.pop(context); Navigator.push(context, MaterialPageRoute(builder: (_) => const DetailScreen())); }, child: const Text('Open details'))]))); }
}

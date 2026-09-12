import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:intl/intl.dart';
import '../providers/app_provider.dart';
import 'map_screen.dart';
import 'detail_screen.dart';

class HomeScreen extends StatefulWidget { const HomeScreen({super.key}); @override State<HomeScreen> createState() => _HomeScreenState(); }
class _HomeScreenState extends State<HomeScreen> {
  int tab = 0;
  @override Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('AgniDrishti'), actions: [IconButton(onPressed: () => context.read<AppProvider>().logout(), icon: const Icon(Icons.logout))]),
    body: tab == 0 ? const _Feed() : const MapScreen(),
    bottomNavigationBar: NavigationBar(selectedIndex: tab, onDestinationSelected: (i) => setState(() => tab = i),
      destinations: const [NavigationDestination(icon: Icon(Icons.list_alt), label: 'Alerts'), NavigationDestination(icon: Icon(Icons.map), label: 'Map')]),
  );
}
class _Feed extends StatelessWidget {
  const _Feed();
  @override Widget build(BuildContext context) => Consumer<AppProvider>(builder: (_, app, __) => RefreshIndicator(
    onRefresh: app.refresh, child: CustomScrollView(slivers: [
      SliverToBoxAdapter(child: Padding(padding: const EdgeInsets.fromLTRB(16, 12, 16, 4), child: Row(children: [
        Expanded(child: DropdownButtonFormField<String>(value: app.severityFilter, decoration: const InputDecoration(labelText: 'Severity'), items: ['all','critical','high','medium','low','unknown'].map((x) => DropdownMenuItem(value: x, child: Text(x))).toList(), onChanged: (v) { app.severityFilter = v!; app.notifyListeners(); })),
        const SizedBox(width: 12), Expanded(child: DropdownButtonFormField<String>(value: app.states.contains(app.stateFilter) ? app.stateFilter : 'all', decoration: const InputDecoration(labelText: 'State'), items: app.states.map((x) => DropdownMenuItem(value: x, child: Text(x == 'all' ? 'All states' : x))).toList(), onChanged: (v) { app.stateFilter = v!; app.notifyListeners(); })),
      ]))),
      if (app.error != null) SliverToBoxAdapter(child: Padding(padding: const EdgeInsets.all(16), child: Text(app.error!, style: const TextStyle(color: Colors.red)))),
      SliverPadding(padding: const EdgeInsets.all(12), sliver: SliverList(delegate: SliverChildBuilderDelegate((_, i) {
        final a = app.filtered[i]; return Card(child: ListTile(
          leading: CircleAvatar(backgroundColor: _color(a.severity), child: const Icon(Icons.local_fire_department, color: Colors.white)),
          title: Text('${a.severity.toUpperCase()}  •  ${a.status}'), subtitle: Text('${a.state ?? 'Unknown'}${a.district == null ? '' : ' / ${a.district}'}\n${a.lastSeen == null ? 'No timestamp' : DateFormat.yMMMd().add_Hm().format(a.lastSeen!.toLocal())}  •  ${a.nDetections} detections'),
          isThreeLine: true, trailing: const Icon(Icons.chevron_right), onTap: () async { await app.loadDetail(a); if (context.mounted) Navigator.push(context, MaterialPageRoute(builder: (_) => const DetailScreen())); },
        ));
      }, childCount: app.filtered.length))),
    ])));
  }
  static Color _color(String s) => s == 'critical' ? Colors.red : s == 'high' ? Colors.deepOrange : s == 'medium' ? Colors.amber.shade800 : Colors.blueGrey;
}

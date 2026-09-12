import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import '../providers/app_provider.dart';
import 'detail_screen.dart';
import 'map_screen.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  int tab = 0;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('AgniDrishti'),
        actions: [
          IconButton(
            onPressed: () => context.read<AppProvider>().logout(),
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: tab == 0 ? const _Feed() : const MapScreen(),
      bottomNavigationBar: NavigationBar(
        selectedIndex: tab,
        onDestinationSelected: (index) => setState(() => tab = index),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.list_alt), label: 'Alerts'),
          NavigationDestination(icon: Icon(Icons.map), label: 'Map'),
        ],
      ),
    );
  }
}

class _Feed extends StatelessWidget {
  const _Feed();

  @override
  Widget build(BuildContext context) {
    return Consumer<AppProvider>(
      builder: (_, app, __) {
        return RefreshIndicator(
          onRefresh: app.refresh,
          child: CustomScrollView(
            slivers: [
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                  child: Row(
                    children: [
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          value: app.severityFilter,
                          decoration: const InputDecoration(labelText: 'Severity'),
                          items: const ['all', 'critical', 'high', 'medium', 'low', 'unknown']
                              .map((value) => DropdownMenuItem(value: value, child: Text(value)))
                              .toList(),
                          onChanged: (value) {
                            app.severityFilter = value!;
                            app.notifyListeners();
                          },
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          value: app.states.contains(app.stateFilter) ? app.stateFilter : 'all',
                          decoration: const InputDecoration(labelText: 'State'),
                          items: app.states
                              .map((value) => DropdownMenuItem(
                                    value: value,
                                    child: Text(value == 'all' ? 'All states' : value),
                                  ))
                              .toList(),
                          onChanged: (value) {
                            app.stateFilter = value!;
                            app.notifyListeners();
                          },
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              if (app.error != null)
                SliverToBoxAdapter(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Text(app.error!, style: const TextStyle(color: Colors.red)),
                  ),
                ),
              SliverPadding(
                padding: const EdgeInsets.all(12),
                sliver: SliverList(
                  delegate: SliverChildBuilderDelegate(
                    (_, index) {
                      final alert = app.filtered[index];
                      return Card(
                        child: ListTile(
                          leading: CircleAvatar(
                            backgroundColor: _color(alert.severity),
                            child: const Icon(Icons.local_fire_department, color: Colors.white),
                          ),
                          title: Text('${alert.severity.toUpperCase()}  •  ${alert.status}'),
                          subtitle: Text(
                            '${alert.state ?? 'Unknown'}'
                            '${alert.district == null ? '' : ' / ${alert.district}'}\n'
                            '${alert.lastSeen == null ? 'No timestamp' : DateFormat.yMMMd().add_Hm().format(alert.lastSeen!.toLocal())}'
                            '  •  ${alert.nDetections} detections',
                          ),
                          isThreeLine: true,
                          trailing: const Icon(Icons.chevron_right),
                          onTap: () async {
                            await app.loadDetail(alert);
                            if (context.mounted) {
                              Navigator.push(
                                context,
                                MaterialPageRoute(builder: (_) => const DetailScreen()),
                              );
                            }
                          },
                        ),
                      );
                    },
                    childCount: app.filtered.length,
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  static Color _color(String severity) {
    return switch (severity) {
      'critical' => Colors.red,
      'high' => Colors.deepOrange,
      'medium' => Colors.amber,
      _ => Colors.blueGrey,
    };
  }
}

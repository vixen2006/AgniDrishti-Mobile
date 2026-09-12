class Alert {
  Alert({
    required this.key,
    required this.lat,
    required this.lon,
    this.id,
    this.firstSeen,
    this.lastSeen,
    this.nDetections = 0,
    this.maxFrp,
    this.satellites = const [],
    this.night = false,
    this.tier = 'other',
    this.score,
    this.severity = 'unknown',
    this.reasons = const [],
    this.nearestSourceId,
    this.nearestSourceName,
    this.nearestSourceKm,
    this.industrialLanduse,
    this.state,
    this.district,
    this.status = 'new',
    this.statusNote,
    this.statusUpdatedAt,
    this.note,
  });

  final String key;
  final dynamic id;
  final double lat;
  final double lon;
  final DateTime? firstSeen;
  final DateTime? lastSeen;
  final int nDetections;
  final double? maxFrp;
  final List<String> satellites;
  final bool night;
  final String tier;
  final double? score;
  final String severity;
  final List<String> reasons;
  final String? nearestSourceId, nearestSourceName;
  final double? nearestSourceKm;
  final String? industrialLanduse, state, district, statusNote, statusUpdatedAt, note;
  final String status;

  factory Alert.fromJson(Map<String, dynamic> j) {
    double? number(dynamic value) => value is num ? value.toDouble() : double.tryParse('$value');
    DateTime? date(dynamic value) => value == null ? null : DateTime.tryParse('$value');
    String severity(dynamic value) {
      if (value is num) {
        final index = value.toInt().clamp(0, 4).toInt();
        return const ['low', 'medium', 'high', 'critical', 'critical'][index];
      }
      final normalized = '$value'.toLowerCase();
      return {'0': 'low', '1': 'medium', '2': 'high', '3': 'critical'}.containsKey(normalized)
          ? {'0': 'low', '1': 'medium', '2': 'high', '3': 'critical'}[normalized]!
          : normalized;
    }
    return Alert(
      key: '${j['key'] ?? j['id'] ?? ''}',
      id: j['id'],
      lat: number(j['lat']) ?? 0,
      lon: number(j['lon']) ?? 0,
      firstSeen: date(j['first_seen']),
      lastSeen: date(j['last_seen']),
      nDetections: (j['n_detections'] as num?)?.toInt() ?? 0,
      maxFrp: number(j['max_frp']),
      satellites: (j['satellites'] is List) ? (j['satellites'] as List).map((e) => '$e').toList() : const [],
      night: j['night'] == true,
      tier: '${j['tier'] ?? 'other'}',
      score: number(j['score']),
      severity: severity(j['severity'] ?? 'unknown'),
      reasons: (j['reasons'] is List) ? (j['reasons'] as List).map((e) => '$e').toList() : const [],
      nearestSourceId: j['nearest_source_id']?.toString(),
      nearestSourceName: j['nearest_source_name']?.toString(),
      nearestSourceKm: number(j['nearest_source_km']),
      industrialLanduse: j['industrial_landuse']?.toString(),
      state: j['state']?.toString(),
      district: j['district']?.toString(),
      status: '${j['status'] ?? 'new'}',
      statusNote: j['status_note']?.toString(),
      statusUpdatedAt: j['status_updated_at']?.toString(),
      note: j['note']?.toString(),
    );
  }
}

import 'package:flutter_test/flutter_test.dart';
import 'package:agnidrishti_app/models/alert.dart';

void main() {
  test('parses documented alert fields and optional values', () {
    final alert = Alert.fromJson({'key': 'x', 'lat': 12, 'lon': 77, 'severity': 'high', 'status': 'new', 'reasons': ['night']});
    expect(alert.key, 'x');
    expect(alert.lat, 12);
    expect(alert.reasons, ['night']);
  });
}

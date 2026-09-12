# AgniDrishti mobile

Flutter client for the AgniDrishti `alerts2` API.

## Setup

1. Install Flutter 3.22 or newer. If platform folders are not present, run `flutter create .` in this directory once, then run `flutter pub get`.
2. Start the API (`uvicorn server.app:app --reload`, from the repository root).
3. Run `flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000` on an Android emulator. Use `http://127.0.0.1:8000` for iOS simulator, or the host LAN address on a physical device.
4. The login screen stores the API base URL, display name, and optional write token in secure storage. Leave the token blank when the backend is running without `AGNI_WRITE_TOKEN`.
5. For production, configure HTTPS and set `AGNI_WRITE_TOKEN` on the API. The stored token is sent as `X-Agni-Token` on every request (reads tolerate the header; status writes require it when configured).

## Notifications

The app includes a notification service and local notification scaffolding. Add Firebase Android/iOS configuration (`google-services.json`, `GoogleService-Info.plist`, platform build changes) before enabling push. In `lib/services/notification_service.dart`, uncomment Firebase initialization after adding those files and request platform permissions. The app remains fully usable with notifications disabled.

## API contract

The client calls `GET /api/alerts2?tier=all&status=all`, `GET /api/alerts2/{key}`, and `POST /api/alerts2/{key}/status` with `{status,note,by}`. The backend also exposes the lightweight `GET /api/alerts2.geojson` map projection. It accepts the documented `generated_at`, `summary`, `alerts`, `note`, `detections`, and `history` fields and tolerates missing optional values.

## Manual work still required

- Create Firebase project credentials, run `flutterfire configure`, add `google-services.json` and `GoogleService-Info.plist`, and enable the platform Firebase build plugins.
- Set `API_BASE_URL` per environment; Android emulators use `http://10.0.2.2:8000`, while physical devices need a reachable HTTPS/LAN URL.
- No backend endpoint is missing for the app: triage uses `/api/alerts2/{key}/status`, and `/api/alerts2.geojson` is the mobile map endpoint added for this client.

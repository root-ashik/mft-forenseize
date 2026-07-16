Place the built connector APK here as `mft-pro-connector.apk`.

Build from project root (requires Android Studio / SDK + Gradle):

    .\scripts\build_connector_apk.ps1

Or open `connector-app/` in Android Studio and run **Build > Build APK(s)**,
then copy the release APK to this folder.

If the APK is not bundled, MFT-Pro can still install it:
1. During acquisition, click **Browse APK...** on the connector step
2. Select your built `mft-pro-connector.apk` file
3. Click **Install**

You can also set a permanent path in `config/settings.json`:

    { "connector_apk_path": "C:\\path\\to\\mft-pro-connector.apk" }

Or set environment variable `MFT_PRO_CONNECTOR_APK`.

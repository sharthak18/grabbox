# Android Play Store readiness

**Status:** preparation in progress; this document does not claim Play approval.

## Product scope and IDM comparison

GrabBox does not include Internet Download Manager source code, artwork, or interface assets. The Android application is implemented in Kotlin and Jetpack Compose. References to “IDM-style” behavior describe independently implemented product patterns, not code reuse or feature parity.

The current Android app includes a download queue, pause/resume/cancel/retry controls, segmented direct-file downloads when the server supports byte ranges, connection and speed settings, notifications, and link sharing. It is not yet an IDM replacement. Notable gaps include scheduled downloads, categories and queue rules, clipboard monitoring, batch imports, per-download connection/rate controls, and robust recovery after device-level process termination or reboot. Site extraction relies on yt-dlp and may change as websites change. Torrent support is desktop-only.

## Current engineering status

- Application ID: `app.grabbox`; minimum supported version: Android 7.0 (API 24).
- The current Play submission target is API 36. The working branch raises `compileSdk` and `targetSdk` to 36.
- CI builds the existing debug APKs and a separate, unsigned release Android App Bundle (AAB). The AAB is a build artifact, not a Play-upload-ready package. Do not commit signing keys or expose them to ordinary CI jobs.
- The app still requests `MANAGE_EXTERNAL_STORAGE` and writes to direct filesystem paths. This is a significant Play policy risk and a release blocker: a download manager is not automatically an eligible use case for broad file access. The storage implementation must be redesigned around app-private staging, MediaStore for public Downloads output, and the Storage Access Framework for user-selected folders. Then remove broad storage access and test pause/resume, filename conflicts, large files, and permission revocation. Do not assume Play will approve the current declaration.
- The GitHub release workflow still produces debug-signed per-ABI APKs rather than a signed Play release. The account owner must configure Play App Signing and an upload key in Play Console. Private key material must remain outside source control.

## Pre-production checklist

- [ ] Migrate storage to MediaStore and the Storage Access Framework; remove `MANAGE_EXTERNAL_STORAGE` and legacy permissions that are no longer needed.
- [ ] Test Android 7 through the latest supported release, including API 29, API 30+, API 33 notification denial, API 34+ foreground-service behavior, and API 36. Cover tablets and foldables, low storage, removable storage, revoked folder access, process death, reboot, pause/resume, and large files.
- [ ] Confirm that long-running downloads use a background execution mechanism permitted by current Android requirements. Test with the app backgrounded and after system termination.
- [ ] Build a signed upload artifact using the account owner's upload key and enroll in Play App Signing. Keep key material out of Git and non-secret CI.
- [ ] Review third-party licenses and notices, yt-dlp and ffmpeg distribution terms, export/compliance declarations, and relevant site terms.
- [ ] Publish a privacy policy that reflects the app's actual behavior. Complete the Data safety, app access, advertising, target-audience, content-rating, and data-handling declarations accurately.
- [ ] Prepare the store listing: app name, descriptions, screenshots, high-resolution icon, feature graphic, support contact, and privacy-policy URL. Ensure all claims match the released build.
- [ ] Test on physical devices and review Play pre-launch reports, crashes, ANRs, accessibility, and performance.
- [ ] Check whether the developer account is subject to Google's new-personal-account testing gate. If it applies, the current requirement is 12 opted-in testers for 14 consecutive days before applying for production access.
- [ ] Submit to testing and production only after the preceding items are complete and the account owner approves the release.

CI compilation does not replace runtime testing or guarantee Play approval.

## Official references

- [Google Play target API requirements](https://developer.android.com/google/play/requirements/target-sdk)
- [Google Play all-files-access policy](https://support.google.com/googleplay/android-developer/answer/10467955)
- [Android storage access guidance](https://developer.android.com/training/data-storage)
- [Play App Signing](https://developer.android.com/studio/publish/app-signing)
- [Testing requirements for new personal accounts](https://support.google.com/googleplay/android-developer/answer/14151465)

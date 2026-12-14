# Android Play Store readiness

Last audited: 2026-10-18. This is a readiness tracker, not a claim of Play approval.

## IDM comparison — what GrabBox means by “IDM-like”

GrabBox has **not copied Internet Download Manager source code, assets, or UI**. The Android app is Kotlin/Jetpack Compose code written for GrabBox. IDM is a commercial product, not an implementation dependency. We independently implemented familiar download-manager behaviors (queue, pause/resume/cancel/retry, segmented direct-file downloads where servers support ranges, connection count, speed limit, notifications, and browser/share handoff). “IDM-style” in comments/docs means a product pattern, not code reuse or feature parity.

GrabBox is not yet an IDM replacement. Notable differences/omissions include browser interception/extensions on Android, scheduled downloads, categories/queues/rules, clipboard monitoring, batch imports, per-download connection/rate controls, and robust device-wide failure/reboot recovery. Site extraction comes from bundled yt-dlp and is inherently subject to upstream/site changes. Desktop torrents are not in the Android app.

## Current engineering status

- Package ID: `app.grabbox`; min Android 7 / API 24.
- `compileSdk` / `targetSdk` raised to 36 in this branch to meet the current phone/tablet Play target requirement.
- CI now builds the existing debug APKs and a **separate unsigned release AAB** for review/testing. The AAB is not signed for Play upload; signing secrets must not be committed or placed in ordinary CI.
- Current app still declares and requests `MANAGE_EXTERNAL_STORAGE`, and download code writes direct filesystem paths. This is a **Play Console policy risk and a release blocker**: a download manager is not automatically an allowed all-files-access use case. Before production submission, replace broad storage access with a privacy-preserving design (temporary app-private downloads plus MediaStore for the default Downloads destination, and SAF/document-tree output for a user-chosen folder), then remove the permission and test migration/resume/filename collisions and large files on devices. Do not assume Play will approve the current permission declaration.
- Release version is not set to a Play-ready version and current GitHub release workflow still produces debug-signed per-ABI APKs, not a signed Play release. The account owner must configure Play App Signing/upload key in Play Console; never put the private key in Git.

## Pre-production checklist

- [ ] Migrate storage to MediaStore + SAF, remove `MANAGE_EXTERNAL_STORAGE` and legacy storage permissions where no longer required; request only justified permissions.
- [ ] Test Android 7 through current Android, including API 29, 30+, API 33 notification denial, API 34+ foreground-service behavior, API 36, tablets/foldables, no-space, removable storage, revoking folder access, process death/reboot, pause/resume, and large files.
- [ ] Use a user-initiated data-transfer/background execution approach compliant with current Android foreground-service limits; validate downloads when app is backgrounded and after system termination.
- [ ] Build a signed upload artifact using the account owner's upload key and enroll in Play App Signing. Keep key material out of source control and non-secret CI.
- [ ] Audit all third-party SDK/library licenses, yt-dlp/ffmpeg notices, export/compliance declarations, content/site terms, and source notices.
- [ ] Write and host a real privacy policy matching observed behavior; complete Data safety, app access, ads, target audience, content rating, and data collection declarations truthfully.
- [ ] Prepare store listing (name, short/full description, phone screenshots, high-res icon, feature graphic, support contact, privacy-policy URL); verify every claim in the screenshots and copy.
- [ ] Run internal testing on real devices and inspect Play pre-launch reports, crashes/ANRs, accessibility, and performance. If the developer account is a newly created personal account, confirm whether its closed-testing gate applies; eligible accounts currently need 12 opted-in testers for 14 continuous days before requesting production access.
- [ ] Only after all of the above and the user's explicit go-ahead: submit a closed test, then production. CI success is not runtime QA or Play approval.

## Official references

- [Google Play target API requirements](https://developer.android.com/google/play/requirements/target-sdk)
- [Google Play all-files-access policy](https://support.google.com/googleplay/android-developer/answer/10467955)
- [Android storage access guidance](https://developer.android.com/training/data-storage)
- [Play App Signing](https://developer.android.com/studio/publish/app-signing)
- [New personal-account testing requirements](https://support.google.com/googleplay/android-developer/answer/14151465)

<div align="center">

<img src="assets/legacy-sensor-banner.png" alt="Legacy Sensor promotional artwork" width="850">

# Legacy Sensor — Open Source

**Originally created and developed by ItsVexor / VexorStudio**

![Version](https://img.shields.io/badge/Version-1.7.0%20BETA-8036B5?style=for-the-badge)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D4?style=for-the-badge)
![WebApp](https://img.shields.io/badge/WebApp-Android%20%26%20iOS-333333?style=for-the-badge)

[Official website](https://itsvexor.github.io/LegacySensor/) · [YouTube](https://www.youtube.com/@TheJDVexor) · [TikTok](https://www.tiktok.com/@byitsvexor)

</div>

## About

Legacy Sensor is a motion-tracking alternative for compatible Kinect-enabled dance games. This release shares the 1.7.0 BETA development snapshot so developers can explore the implementation, improve tracking and build their own integrations, subject to the applicable licenses.

## Included components

| Component | Description |
| --- | --- |
| FULL | Desktop application with camera and phone sensor functionality |
| LITE | Reconstructed lightweight desktop application |
| WebApp | Mobile browser interface |

The original creator tested the FULL and reconstructed LITE source and Windows executables. Clean-machine portability and shared-module provenance have not been independently verified. Version 1.8.0 and the official website are not included.

## Getting started on Windows

Install a compatible Python version as specified in the existing PC documentation. Open Command Prompt in the `PC` directory and create a fresh virtual environment:

```bat
py -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements_v1_7_0_phone.txt
```

Launch FULL from source:

```bat
python LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py
```

Launch LITE from source:

```bat
python LegacySensor_LITE_v1_7_0.py
```

The Lite generator is `MAKE_LITE_V17.py`. Review it before running it because it may regenerate source files.

For packaged executables, use the supplied Windows builds if present. Follow the in-app setup instructions and the documentation in `PC/README.md` for camera or phone setup. Kinect DLL compatibility depends on the target game; do not assume every game or launcher supports replacement DLLs.

## Building Windows executables

Read `PC/README.md` and `PC/BUILD_GUIDE.md` before building. Review the Repaired V4 PyInstaller spec and included build scripts, checking paths, dependencies and bundled resources. A separate verified Lite spec is not included in the documented snapshot. Test builds on a clean Windows installation before distributing them.

## Mobile WebApp

The mobile entry point is `webapp.html`. Serve it over HTTPS or localhost. For access from a separate phone, use a reachable HTTPS host and trusted TLS configuration. Local hosting assets are located in `PC/phone_sensor_webapp`.

Review backend endpoints and service-worker configuration before deployment. Generate your own TLS credentials and keep private keys outside the web root. Cloud service access is not transferred with this source release.

## Community development

Developers are welcome to investigate tracking, improve compatibility and adapt the released code for their own projects under the applicable licenses. Please document your changes and distinguish modified builds from the original release. Use GitHub Issues to report reproducible bugs, including the game version, operating system and tracking mode.

## Licensing and third-party components

Consult the repository's applicable license files before copying, modifying or redistributing code. Third-party assets, models, DLLs and dependencies may have separate terms; this release does not grant rights to them. Do not redistribute components whose permissions have not been verified. This is an independent community project and is not an official Ubisoft or Microsoft product.

## Credits

**Original creator and developer: ItsVexor / VexorStudio**

Thank you to everyone who tested Legacy Sensor and helped improve the project.

<div align="center">
<img src="assets/vexorstudio.webp" width="300" alt="VexorStudio">

Created by ItsVexor · Built for the community
</div>

<div align="center">

<img src="assets/vexorstudio.webp" width="480" alt="VexorStudio">

# VexorStudio Open Source

**Created by ItsVexor · Built for the community**

Independent game and software development.

[![YouTube](https://img.shields.io/badge/YouTube-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://www.youtube.com/@TheJDVexor)
[![TikTok](https://img.shields.io/badge/TikTok-000000?style=for-the-badge&logo=tiktok&logoColor=white)](https://www.tiktok.com/@byitsvexor)

## Credits & Attribution

Legacy Sensor was originally created and developed by **ItsVexor / VexorStudio**.

If you use, modify, redistribute or integrate Legacy Sensor or any part of its source code into your own projects, games or modifications, please retain proper credit to the original creator.

Suggested attribution:

**Based on Legacy Sensor — originally created and developed by ItsVexor / VexorStudio.**

Please include a link to the original project whenever possible:

https://itsvexor.github.io/LegacySensor/

Community contributions, improvements, forks and custom implementations are welcome. However, please respect the original authorship and do not claim the original Legacy Sensor project as your own creation.

Thank you for respecting the work behind Legacy Sensor and supporting its future development! 💜

</div>

---

## Explore our projects

<table>
<tr>
<td width="50%" valign="top" align="center">
<a href="https://itsvexor.github.io/FluffyVerse/"><img src="assets/fluffyverse.png" width="100%" alt="FluffyVerse"></a>
<h3>FluffyVerse</h3>
Your little world. Endless adventures.<br><br>
<a href="https://itsvexor.github.io/FluffyVerse/">Explore FluffyVerse</a>
</td>
<td width="50%" valign="top" align="center">
<a href="https://itsvexor.github.io/Suburbia/"><img src="assets/suburbia.png" width="100%" alt="Suburbia Revival"></a>
<h3>Suburbia Revival</h3>
A story-driven world full of characters and adventures.<br><br>
<a href="https://itsvexor.github.io/Suburbia/">Explore Suburbia Revival</a>
</td>
</tr>
<tr>
<td width="50%" valign="top" align="center">
<a href="https://itsvexor.github.io/LegacySensor/"><img src="assets/legacy-sensor.png" width="100%" alt="Legacy Sensor"></a>
<h3>Legacy Sensor</h3>
An alternative motion tracking solution for Kinect-compatible dance games.<br><br>
<a href="https://itsvexor.github.io/LegacySensor/">Official Legacy Sensor website</a>
</td>
<td width="50%" valign="top" align="center">
<a href="https://itsvexor.github.io/City-Girl-Life-Revival/"><img src="assets/city-girl-life.webp" width="100%" alt="City Girl Life Revival"></a>
<h3>City Girl Life Revival</h3>
Fashion, friendship and a life full of possibilities. Currently in development.<br><br>
<a href="https://itsvexor.github.io/City-Girl-Life-Revival/">Explore City Girl Life Revival</a>
</td>
</tr>
</table>

---

## 🌍 Open Source

This profile is dedicated to sharing selected VexorStudio projects with the community.

### Legacy Sensor — Now Open Source!

Legacy Sensor, Legacy Sensor Lite and the mobile WebApp are now available to the community.

Originally created and developed by **ItsVexor / VexorStudio**.

Developers are welcome to explore the source code, improve tracking, create their own versions and integrate Legacy Sensor into their own projects, in accordance with the applicable licenses.

[![Source Code](https://img.shields.io/badge/GitHub-Source_Code-8A2BE2?style=for-the-badge&logo=github)](https://github.com/VexorstudioitsVexorOpenSource/VexorstudioitsVexorOpenSource/tree/main)

[![Official Website](https://img.shields.io/badge/Legacy_Sensor-Official_Website-blue?style=for-the-badge)](https://itsvexor.github.io/LegacySensor/)

The other projects featured above are not necessarily open source.

## How to use Legacy Sensor

1. Download or build Legacy Sensor FULL or LITE.
2. Select your preferred tracking method.
3. Configure the compatible Kinect10.dll for your game.
4. Launch Legacy Sensor and initialize tracking.
5. Launch your game and enable Kinect support.

Legacy Sensor provides an alternative to physical Kinect hardware by transmitting motion tracking data through a compatible Kinect DLL.

## Kinect DLL Development & Game Compatibility

Legacy Sensor is not limited to a single game or modification.

It is designed to work with games that support Kinect v1 and use the Kinect10.dll interface, provided that the required functions and tracking data are correctly implemented.

### Developing your own Kinect DLL

For developers interested in integrating Legacy Sensor into their own games or modifications, I recommend using [Ghidra](https://ghidra-sre.org/) to analyze game binaries that you are authorized to inspect.

Ghidra can help developers understand:

- Which Kinect functions the game requires
- Which functions are imported from Kinect10.dll
- How the game initializes the Kinect sensor
- How skeleton and joint data are processed
- Which data structures and tracking information the game expects

The Kinect DLL implementation can then be adapted to meet the requirements of the specific game.

### Improving tracking and scoring

Developers are encouraged to experiment with:

- Skeleton joint mapping
- Tracking accuracy
- Coordinate conversion
- Movement smoothing
- Tracking latency
- Scoring compatibility
- Multiplayer tracking
- Alternative pose estimation systems

### Supported projects

Legacy Sensor has been tested with:

- Legacy Offline
- Legacy Lab
- Dreyn's Just Dance 2021

Other Kinect-compatible games and modifications may also be supported by adapting the Kinect DLL implementation.

Compatibility depends on the game's requirements and is not guaranteed for every title.

## Build your own version

Developers can adapt Legacy Sensor to their own projects, improve tracking, create custom interfaces or integrate its functionality directly into their games in accordance with the applicable licenses.

Legacy Sensor was originally created and developed by **ItsVexor / VexorStudio**.

The future of Legacy Sensor is now open to the community.

---

<div align="center">

**© 2026 VexorStudio**

Created by ItsVexor 💜

</div>

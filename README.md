# Novelda UWB Demos

![New: SDK 1.0](https://img.shields.io/badge/NEW-SDK%201.0-brightgreen)

> **Note:** SDK 1.0 is released. 
>
> SDK 1.0 brings the Ultra-Low-Power Presence (ULPP) product, enabling battery powered presence detections with a range of predefined Application Presets, each with measured average power consumption metrics.
> And if that isn't enough, we let you tweak almost everything. 
> 
> We have increased the number of supported platforms both for host and embedded devices.
>
> Setting up the demos is just one setup script. No more difficult configuration stages.
> 
> Use any python version from 3.12, 3.13, 3.14, 3.15
> We will no longer require a login to the X7 documentation space. 

This repository contains the Python code for running the Python demos that come with the Novelda X7 SDK.

The documentation for supported platforms, the demos, including installation, the demo launcher and each demo, is found at [dev.novelda.com/X7](https://dev.novelda.com/X7).

![The NOVELDA X7F202 Development Kit](Images/index-novelda-x7-dk-white-background.jpg)

*The NOVELDA X7F202 Development Kit*

## Demos

The demos cover the two radar products for the X7F202 sensor module:

| Ultra-Low-Power Presence (ULPP) | RadarDirect |
| ------------------------------- | ----------- |
| ![ULPP demo, top view: a person walks into the detection zone, is detected, and walks out again](Images/ulpp-demo.gif) | ![RadarDirect demo, 3D Range-Doppler map of a person standing still, walking towards the radar and away again](Images/radardirect-demo.gif) |
| Presence detection running on the X7. Outputs the presence state, the (X,Y) position of the target and a confidence value (0-100). | Raw complex baseband radar frames, for your own signal processing. Shown here with Range-Doppler processing and beamforming. |

> **Note:** This version of the demos, for SDK 1.0, is a breaking change. Older versions of the demos will be deprecated. You can still get their code from the git history of this repository.

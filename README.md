# AI Traffic Control System

Smart 4-lane traffic signal system with real-time AI decision making.

## Hardware
- ESP32-WROOM-32 (WiFi + sensor reading + LED control)
- STM32 (UART master controller)
- HC-SR04 ultrasonic sensors × 4 (vehicle distance)
- IR sensors × 4 (vehicle detection)
- RGB LEDs × 12 (traffic lights — Red / Yellow / Green per lane)
- 3D cardboard 4-way intersection model

## Software Stack
- MicroPython on ESP32 and STM32
- Flask + SQLite backend
- Claude AI (claude-sonnet-4-20250514) for adaptive signal timing
- Deployed on Vercel (free tier)
- Chart.js for live data visualisation

## Live Dashboard
> https://YOUR-APP.vercel.app

## How AI works
Every traffic cycle, sensor data (vehicle presence + distance) is sent
to the Flask backend. Claude AI analyses the density per lane and assigns
optimal green light durations (3–10 seconds) per lane in real time.
Every decision is logged to SQLite with the AI's reasoning.

## Folder structure
```
ai-traffic-system/
├── vercel.json          — Vercel deployment config
├── requirements.txt     — Python dependencies
├── api/
│   └── index.py         — Full Flask app + simulation + AI + dashboard
├── esp32/
│   ├── main.py          — MicroPython firmware for ESP32
│   └── hcsr04.py        — HC-SR04 ultrasonic driver
├── stm32/
│   └── main.py          — MicroPython firmware for STM32
└── docs/
    └── pin_reference.md — All GPIO pin assignments
```

## Run locally
```bash
pip install flask anthropic
set ANTHROPIC_API_KEY=sk-ant-xxxx   # Windows
export ANTHROPIC_API_KEY=sk-ant-xxxx  # Mac/Linux
python api/index.py
# open http://localhost:5000
```

## Deploy on Vercel
1. Push this repo to GitHub
2. Go to vercel.com → Import repo
3. Add environment variable: ANTHROPIC_API_KEY = your key
4. Deploy — done in ~60 seconds

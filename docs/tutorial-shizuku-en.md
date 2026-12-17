# Set up Shizuku for E7M on Android

[简体中文](./tutorial-shizuku.md) · [Shizuku downloads](https://shizuku.rikka.app/download/) · [E7M releases](https://github.com/Kirep-06/E7M/releases)

Install Shizuku and the E7M Android APK on the same phone. E7M requires Android 10 or later. If Shizuku already says **Shizuku is running**, skip to section 3.

| Your device | How to start Shizuku |
| --- | --- |
| Android 11 or later with wireless debugging | Use section 1. No computer is needed. |
| Android 10 or no wireless debugging option | Use a computer and a USB data cable. See section 2. |
| Already rooted | Use **Start via root** in Shizuku, approve the request, then go to section 3. |

The screenshots show a phone set to Chinese. Match the Chinese labels in parentheses to the buttons on the screen. The code in the screenshot is an example. Enter the current code shown on your own phone.

## 1. Start with wireless debugging

### Enable debugging

Connect to a trusted Wi-Fi network and allow Shizuku notifications. Search Settings for **Developer options** (开发者选项). If hidden, open **About phone** and tap **Build number** seven times. On Samsung, open **Software information** first. On Xiaomi, look for the OS or MIUI version. See the [brand guide in Chinese](./tutorial-shizuku-brands.md) for other menu locations.

Turn on the main **Developer options** switch. Under **Debugging**, turn on **USB debugging** (USB 调试) and **Wireless debugging** (无线调试). Tap the **Wireless debugging** label to open its settings.

<img src="./tutorial/images/shizuku/01-developer.png" alt="Developer options master switch" width="300" /> <img src="./tutorial/images/shizuku/02-debug.png" alt="USB debugging and Wireless debugging switches" width="300" />

### Pair the phone with Shizuku

1. In Shizuku, find **Start via Wireless debugging** (通过无线调试启动). Tap **Pairing** (配对), the middle button.
2. Return to **Wireless debugging**. Check that the top switch is on. Tap **Pair device with pairing code** (使用配对码配对设备), the row below the QR code option.

<img src="./tutorial/images/shizuku/04-home.png" alt="Pairing and Start buttons in Shizuku" width="300" /> <img src="./tutorial/images/shizuku/03-wireless.png" alt="Pair device with pairing code below the QR code option" width="300" />

**Enter the code**

1. Leave the dialog open. Note the six digits under **Wi-Fi pairing code** (WLAN 配对码). The IP address and port are separate.
2. Swipe down to open notifications. Expand the Shizuku notification, tap **Enter pairing code** (输入配对码), type the six digits, and send.

<img src="./tutorial/images/shizuku/05-code.png" alt="Wi-Fi pairing code above the IP address and port" width="300" /> <img src="./tutorial/images/shizuku/06-notification.png" alt="Enter pairing code in the Shizuku notification" width="300" />

### Start the service

After pairing, return to the same Shizuku panel and tap **Start** (启动), the bottom button. The launcher may close automatically after it reports **Service started**. Check the Shizuku home screen for **Shizuku is running** before going to section 3.

<img src="./tutorial/images/shizuku/07-started.png" alt="Launcher reporting Service started" width="420" />

**After restarting your phone**, reconnect to Wi-Fi, enable wireless debugging, and tap **Start** again. Pair again only if prompted.

## 2. Start with a computer

1. Enable **Developer options** and **USB debugging** as described above. You can skip wireless pairing.
2. Download [Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools) for your computer and extract the archive. Open PowerShell on Windows or Terminal on macOS or Linux in the folder containing `adb` or `adb.exe`.
3. Unlock the phone, connect it with a USB data cable, and run the following command.

```sh
./adb devices
```

Approve the debugging prompt only if you recognize the computer. Run the command again. If the list is empty, check the cable and USB debugging. If the status is `unauthorized`, check the prompt on your phone. Disconnect other devices and close emulators before continuing.

Once only your phone is listed with status `device`, open **Start by connecting to a computer** in Shizuku. Tap **View command** (查看命令). Copy the command into the same terminal, replacing the initial `adb` with `./adb`. Use the command shown by your app if it differs from this [official example](https://shizuku.rikka.app/guide/setup/).

```sh
./adb shell sh /sdcard/Android/data/moe.shizuku.privileged.api/start.sh
```

Check that Shizuku is running on your phone. After a phone restart, reconnect the USB cable and repeat the device check and startup command.

## 3. Allow E7M to use Shizuku

1. Open E7M. Check that the request names **E7M**, then tap **Allow** (允许).
2. If there is no prompt, open **Authorized applications** (已授权应用) in Shizuku and enable E7M. Return to E7M and tap **Reload service** (重新加载服务) if available.
3. In E7M, select the server that matches your game installation. Create an empty configuration and add only **Start game** (开启游戏). Keep the screen on and run it once. Confirm the game opens and reaches the lobby before adding other tasks.

## 4. Troubleshooting

| What happens | What to try |
| --- | --- |
| Shizuku keeps searching or the notification is missing | Allow notifications and background activity. Open a fresh pairing dialog. If you can see a code but cannot submit it, try the [Termux fallback in Chinese](./tutorial-shizuku-termux.md) or section 2. |
| Pairing succeeds but the service does not start | Turn wireless debugging off and on, then tap **Start** in Shizuku. |
| ADB permissions are restricted | Check the [official troubleshooting guide](https://shizuku.rikka.app/guide/setup/). Termux uses the same system permissions. |
| Shizuku stops in the background | Check battery restrictions and whether debugging is still enabled. Note whether the service stops when switching apps or waking the phone. |

When reporting a problem, include the model, Android and manufacturer software versions, Shizuku version, startup method, and the step that failed. Hide pairing codes, device names, and network addresses in screenshots.

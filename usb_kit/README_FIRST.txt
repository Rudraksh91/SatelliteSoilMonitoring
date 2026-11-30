TERRA-CORE AgriSat  -  pendrive kit
===================================

Plug the pendrive in, open it,{FOLDER_STEP} and double-click the START_TERRA-CORE file for your computer.
The TERRA-CORE animation opens FULL SCREEN with no browser bars, then offers three big buttons: RUN THE DEMO, WATCH HOW IT WORKS (the animated video) or INSTALL ON A RASPBERRY PI.
Close it with Alt+F4 (Windows) or Cmd+Q (Mac).

If the start file does not work (any computer, demo only): double-click  OPEN_TERRA-CORE.html . It opens the welcome page and the demo in your browser,
with no extra program needed. (Install needs the START_HERE launcher below, on a Raspberry Pi.)

  Windows              : double-click  START_TERRA-CORE_Windows.bat      (needs Microsoft Edge or Google Chrome; both are normal)
  Mac                  : double-click  START_TERRA-CORE_Mac.command   (or:  bash START_TERRA-CORE_Mac.command)
  Raspberry Pi / Linux : open a terminal and type
                           bash /media/$USER/{PATH}START_HERE_RaspberryPi_or_Linux.sh
                         (pendrives are mounted without the "run" permission, so the word "bash" is needed;
                          the file manager's double-click may not work for the same reason)
  Mac / Pi: close the black Terminal window too, or click Exit on the page, to stop the launcher.

WHAT THE CHOICES DO
  Installation guide : a step-by-step, printable guide to wire and install everything on a Raspberry Pi (also as a PDF).
  Watch how it works : a 100-second animated video that explains the whole app (satellites, the daily decision, the Raspberry Pi, long-range radio to the fields,
                       the farmer app, honesty about estimates). Captions in English, Hindi and Gujarati; voice in English and Hindi.
                       Space = pause, arrows = previous / next scene.
  Run the demo : opens the TERRA-CORE AgriSat dashboard in your browser, from the pendrive. It works without internet
                 (a saved snapshot of the data, dated in the corner of the screen). With internet, live weather and
                 maps appear too. Nothing is installed or changed on the computer.
  Install      : ONLY on a Raspberry Pi (the page switches the button off on anything else). It asks you to confirm, then opens a
                 terminal that installs the irrigation gateway: a service that starts at boot, closes the valve on any fault,
                 checks the daily decision, and updates itself with signed updates only. Needs internet and the Pi's password.

AFTER INSTALLING ON THE PI
  * The installer prints a COMMAND KEY. Keep it secret; type the same key into the dashboard's CMD KEY button.
  * The Pi starts in MANUAL mode. Turn AUTO on only after the valve, flow and zone values are measured and entered.
  * Commands:  sudo agrisat status | logs | key | auto on|off | update | uninstall

START BY ITSELF ON YOUR OWN WINDOWS PC (optional)
  Windows will not start a program from a pendrive by itself, so the first time you double-click START_TERRA-CORE_Windows.bat on a
  PC it asks once: "Start TERRA-CORE automatically whenever THIS pendrive is plugged into THIS PC?"  Answer Y and from then on that
  PC starts the full-screen TERRA-CORE animation by itself when you plug this pendrive in. It is safe by design:
    * only THIS exact pendrive (matched by its volume serial number), never another drive called TERRA-CORE
    * only for your Windows user; no administrator rights; one small hidden background script in your Startup folder
    * undo any time: launcher\Remove_AutoStart.bat on the pendrive
  (If you erase / reformat the pendrive its serial number changes: just answer Y again.)
  On someone else's PC this is a decision for them: nothing is installed unless they press Y.

HONEST LIMITS
  * The welcome page cannot appear by itself the moment you plug the drive in. Windows and macOS block that on purpose, and
    drives that fake a CD to get around it need special hardware. One double-click is the closest it can get.
    (autorun.inf only gives the drive its TERRA-CORE name and logo in Windows Explorer; Windows ignores any command in it.)
  * The Windows launcher, the auto-start setting and the Raspberry Pi install button were written but not tested on a real Windows PC / Raspberry Pi.
    If the Windows launcher fails, open  demo\welcome.html  directly (demo only), or run it on a Mac / Raspberry Pi.
  * The demo is a snapshot. The installed system's accuracy depends on the soil, flow and zone values you measure.

ONLY TWO FILES ARE SHOWN
  Everything else on the drive (demo, installer, launcher, this file...) is marked hidden so the drive looks clean.
  To see it: Windows Explorer > View > Show > Hidden items;  Mac Finder: Cmd+Shift+.  (This README is one of them.)

CHECK THE FILES
  SHA256SUMS lists a fingerprint of every file. On a Pi:  cd {PATH_CD} && sha256sum -c SHA256SUMS

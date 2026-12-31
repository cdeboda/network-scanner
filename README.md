# Network Scanner

Finds the devices on a network and shows what they are. Works on any network, and can check AV devices building by building against a master IP list.

## Starting it

1. Extract the whole zip to a folder you can write to, such as Documents.
2. Double-click "Network Scanner.bat".
3. The app opens in your browser. Keep the black window open while you use it. To stop, choose Quit in the app, which closes the black window and the browser tab. If the browser keeps the tab open, close it yourself.

On a new install, the Getting started steps on the Scan tab lead you through adding locations, a first scan and choosing your Excel list.

Nothing is installed and no administrator rights are needed. The app runs only on your computer, and other computers cannot open it.

## Getting it from GitHub

Most people should download the newest full zip from the repository's Releases page. Small updates only have the app-only zip, and link to it. It has everything, so follow the steps above.

Setup.bat is only for a source download (Code, then Download ZIP), which has no python folder. Extract the zip and double-click "Setup.bat". It downloads Python from nuget.org, checks it and makes the python folder, and installs nothing on your computer. Then start the app with "Network Scanner.bat".

## Scanning

1. Connect to the network you want to scan. MAC addresses can only be read from the network you are connected to.
2. Pick the location. The app starts on the one you are connected to when it recognizes the network.
3. Choose All, Static, DHCP or Custom, then Start scan.

Once results are showing, these choices fold up to one line. Choose Change to open them again.

A choice stays greyed out until that location has the range it needs. The link beside the choices, such as "Add DHCP range", opens Settings at the right box.

"All" is every address at the location, and is chosen when the app starts and when the location or profile changes. It scans the location's whole block, or its static and DHCP ranges together if Settings has no whole block for it. "Custom" is any range you type.

"Static" and "DHCP" labels come from the ranges you entered. A device outside both has no label. A scan cannot tell how a device actually got its address.

The location changes by itself when you connect to another location's network. If that location is in another profile, a button beside the list switches to it. A scan that is running is never changed.

On a network that no profile has, switch the profile at the top right to General. It scans the network you are connected to.

On your own network, addresses that stay silent are checked again automatically. If devices are still missing, choose Thorough under Settings, Scan settings.

Click a device for everything the scan learned about it. There you can give it a custom name and notes, or choose "Check again" to rescan only that device. If it does not answer, its earlier details are kept. Scans are saved automatically, and each one is compared with the last scan of the same range. In History you can add a short note to a saved scan, such as "after switch replacement", to tell it apart later.

To copy an IP or MAC address from Scan or Devices, point at it and choose the copy icon. In a device window, this also works for the manufacturer, hostname, model, firmware version and serial number.

"Since last scan" compares a scan with the one before it, of the same range:

- **New device:** no earlier scan in this profile found it
- **Returned:** seen before, but not in the last scan
- **Not in last scan:** the app has no record of whether it was seen before
- **Previously at** an address: the same device, now at another IP
- **New device at this IP** or **Different device at this IP:** another device had this address in the last scan
- **No change:** the same device at the same address
- **Same IP:** something answered at the same address, but a MAC address was missing, so the app can't tell if it is the same device.

The buttons above the results count each kind of change. Click one to see only those devices. "Didn't answer" lists the devices from the last scan that are missing now, and All goes back to the whole list.

Columns with nothing in them are hidden. Tick one under Columns to keep it. Serial number and Firmware version are there only when you tick them. On Devices, My notes appears once a device has one.

To see only some devices, choose the filter icon in a column heading, such as Manufacturer, and tick one or more choices. What is filtered is listed above the table, where the "×" clears it. Filters do not change what an export includes.

"Make a rule" on a device uses something the scan found, such as the hostname or page title, to name every device like it. It lists the devices the rule covers before you save. Tick "Make it a global rule" to use it in every profile.

## All your devices

"Devices" lists every device seen with the current profile, when it was first and last seen, and your names and notes. Click a column heading to sort by it, and choose which columns to show under Columns. Compact shows each device on one line, with its name and type. Click a device for the rest. Sort by "Last seen, oldest first" to find devices that have gone quiet. The filter icon in the Device heading picks by manufacturer, model or device type.

Phones and tablets often use a made-up MAC address and change it, so one can be listed several times. "Hide randomized MACs" leaves them out, except any with a name or notes. They are still scanned and saved.

"Export" saves every device in the profile, with your names, notes and dates, as an Excel or CSV file. It leaves out randomized MACs only while they are hidden. Exports, saved scans and backups can hold serial numbers, so take care when you share them.

Names and notes follow a device by its MAC address, even when its IP changes. When the MAC cannot be read (another network), they stay with the IP address. Some phones and laptops change their MAC, and then appear as a new device. If one has the same name as an earlier device with a made-up MAC, and the two were never seen at the same time, the app says it is "Probably the same as" that device. This is only a guess, and nothing is merged. Names that many devices share, such as "iPhone", are not used.

## Finding a free IP address

"Free IPs" goes through a location's static range and sorts every address by what your saved scans and your Excel list say about it:

- **Likely free:** No finished scan got an answer, and your list has no device there
- **Used before:** Quiet now, but something answered earlier. It may only be turned off
- **In use, not in your list:** Something answered, so don't assign it
- **In your list, never seen:** Your list has a device there that no scan has seen
- **Reserved:** Your list marks it as reserved
- **Not scanned:** No finished scan has covered it. A scan you stop early counts only for the devices it found

Addresses on the profile's skip list, in the DHCP range, or ending in .0 or .255 are left out. So are listed devices that have answered.

A device that is turned off looks the same as an empty address. Before you assign one, type it in "Check addresses" and choose Check now, which contacts up to 256 addresses at a time. Click an address or range in the list to put it in the box, or hold Ctrl to add it to what is there. Nothing is contacted until you choose Check now, and your saved scans and Excel list are not changed. A device that answers is added to Devices.

It also works without an Excel list, using only the scans.

## Comparing with your master list

Open "Compare with list" and choose the Excel file, or enter its location so the app rereads it when it changes. The app only reads the file and never changes it. Its contents are not copied into the app's folders.

Devices are matched by MAC address first, then by IP address.

- **Not in your list:** On the network, not documented
- **In use, but blank:** Your list has the IP with no device on it
- **Different device:** The MAC or maker does not match your list
- **Different IP:** A listed MAC is at another address
- **Reserved, but now online:** Your note says reserved, but something answered
- **Matches, details missing:** The scan can fill in blank cells
- **Matches:** Nothing to do
- **Listed, not seen:** Has a MAC in your list, but did not answer
- **Unconfirmed:** No MAC in your list, and nothing answered
- **Reserved / not deployed:** Marked by your notes, and nothing answered

A listed device that does not answer may just be switched off. A silent address is not proof that the address is free.

## Settings

Open Settings with the cog at the top right. Each section has its own Save button, and the app asks before closing if something is not saved. A "!" beside a section means something there needs your attention.

- **Profiles:** Locations and their address ranges, one profile for each site. The app comes with an empty one named General. The Profile list there picks which one you are changing, not which one you scan with. "Rename" beside it changes the name. "Fill in empty DHCP ranges" uses the rest of each whole block after the static range. Check the result before you save. "Addresses to skip" lists addresses a scan never contacts.
- **Scan settings:** Speed, waiting times and which ports to check. "Scan speed" fills in the numbers for you, and "Reset to defaults" brings back the original ones. Save to keep either. Point at the "?" beside a setting for what it does and a suggested value.
- **Profile rules:** Your own device rules for one profile. The Profile list is the same one as in Profiles, so both always show the same profile. "Save as a new profile" and "Delete profile", under Profiles, include its rules.
- **Global rules:** Your own device rules for every profile. A profile's own rules are checked first, then these, then the built-in ones.
- **Built-in rules:** Every device type the app can name and what it looks for. You can change the name of a type. To look for different text, add your own rule under Profile rules or Global rules.
- **Manufacturers:** "Check for updates" downloads the latest IEEE list and shows what would be added, renamed or removed, and which of your devices would change. Nothing changes until you choose Apply, and "Undo last update" goes back. This needs internet. Your MAC addresses are never sent anywhere. Your own corrections are kept separately and always win.
- **Appearance:** Light, Dark or Use system setting, a theme color (Teal, Blue, Green, Purple, Rose or Slate), and a text size for the whole app.
- **Backup:** "Back up now" saves everything in the data folder as one zip file in the backups folder, and lists the backups you have. "Restore" goes back to one, after backing up your current data. "Restore from a file" is for a backup from somewhere else, such as another computer. Download important backups to another drive.
- **About:** The version and what is new in it, "Check for updates" and "Install update", where your files are, this readme, the full changelog and a link to the project on GitHub. The version number beside the app's name opens it too.

Drag the bottom edge of the Settings window to make it taller or shorter, or double-click the edge for the normal height. The height is remembered.

Drag a column edge to resize it, or double-click the edge to fit its contents. Drag a column heading sideways to move the column, or select it and press Shift with the left or right arrow key. Both are remembered. "Reset columns" puts the order and the widths back.

## Folders

- **Network Scanner.bat:** Starts the app
- **README.md:** This file
- **CHANGELOG.md:** What changed in each version
- **app:** The program. Updates replace this folder.
- **python:** Python from the Python Software Foundation
- **data:** Your profiles, settings, corrections and scans. Updates never touch this folder. Copy it to another computer to take your setup with you. Each profile is a file in `data\profiles`, named after the profile. To rename one, use "Rename" under Settings, Profiles. Scans are in `data\scans`, in a folder for each profile.
- **backups:** Your backups, once you make one. Updates never touch it.

## Updating

To see if there is a newer version, choose "Check for updates" under Settings, About. It sends nothing about your network, and shows what is new in every version since yours. This needs internet. The app asks GitHub only when you choose it, unless you turn on "Check when the app starts" there. It then shows "Update available" beside the version when there is one. It never installs anything by itself.

"Install update" then downloads the new version, with a bar that shows how much has arrived (the black window shows the other steps), checks that it arrived intact, backs up your data, replaces the program files and starts the app again. Your data stays as it is. If the new version does not start, the old one is put back. Keep the black window open meanwhile. The app keeps the 5 newest backups it made before an update, and never deletes the ones you made.

Now and then a version also needs a newer Python. The download is then larger, and a new black window opens to finish the update while the old one closes. If it fails, both the old app and the old Python are put back.

If the update is cut off, for example by a power loss, the next start puts the old version back. If the app still does not start, update by hand as below. If that does not help, extract the full zip somewhere else and replace the "app" and "python" folders with the new ones. Your data is not affected.

A copy made with Git, such as with "git clone", can't update itself. To change that, quit the app, turn on View, Show, Hidden items in File Explorer, and rename the ".git" folder beside "Network Scanner.bat" to "git-old". Then start the app and check for updates again. If you change the code there, update with Git instead: "Pull origin" in GitHub Desktop, or "git pull".

To update by hand, if the version does not need a newer Python:

1. Quit Network Scanner.
2. Delete the "app" folder, and "update-unfinished.txt" if it is there.
3. Extract the app-only zip into the same place. Replace the readme, changelog and launcher when Windows asks.

Use the full zip to set up another computer.

## If something goes wrong

- **Windows shows a warning:** Right-click the zip, choose Properties, tick Unblock, then extract it again.
- **The browser does not open:** Go to the address shown in the black window.
- **No MAC addresses:** You are not connected to that network.
- **Few or no devices:** Check the location, then choose Thorough under Settings, Scan settings.

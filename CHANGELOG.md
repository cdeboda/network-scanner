# Changelog

## 1.25.2 - 2026-12-31
- **Changed:** In a device window, point at the IP address, MAC address, manufacturer, hostname, model, firmware version or serial number to copy it. These replace the Copy MAC button.
- **Changed:** A device window also closes with the X at its top right or a click outside it. If you typed a name or notes and did not save them, every way of leaving the window asks whether to save or discard them.
- **Changed:** The My notes box in a device window grows with your notes.
- **Changed:** A copy icon shows a check mark for a moment after it copied.
- **Changed:** My notes on Devices shows the line breaks you typed. The compact view keeps one line per device.
- **Fixed:** Excel and CSV exports keep the line breaks in My notes.
- **Fixed:** A name or note with half an emoji in it no longer stops device names, notes and dates from being saved.
- **Fixed:** If a scan can't be saved for any reason, its results say so.

## 1.25.1 - 2026-12-30
- **Changed:** When a copy made with Git can't update itself, About says so and how to change that.
- **Changed:** Apple TV, HomePod, Roku TV, TP-Link switches and access points, and Shark and Ninja appliances have their own device types.
- **Changed:** A ratgdo garage door controller is shown as a garage door opener.
- **Fixed:** An NVIDIA Shield no longer shows the version of its Google Cast program as its firmware version.

## 1.25.0 - 2026-12-30
- **New:** Firmware version is a column you can add to the results under Columns. The exports of scans and of the Devices list have it too.
- **New:** Scans read the model and software version of Apple TVs, HomePods and other Apple devices that announce AirPlay.
- **New:** Scans read the version of Home Assistant and VMware ESXi, and the version and board of ESPHome devices, without a sign-in.
- **New:** Scans read the serial number and firmware version on the information page of Brother printers.
- **New:** TP-Link business switches and access points get their model from their standard hostname, and Nest thermostats their serial number.
- **New:** Device types for firewalls (pfSense, OPNsense), Home Assistant, VMware servers, NVIDIA Shield, Nest thermostats, and Samsung and LG appliances.
- **Changed:** The title with the number of devices, the change buttons, and the row with search, Columns and Export stay in view when you scroll through a scan. In a low window they still scroll away, to leave room for the list.
- **Changed:** About has a "View on GitHub" link beside the build date. It opens the project page in a new browser tab.
- **Fixed:** A Google speaker in a speaker group shows its own name and model, not those of the group.
- **Fixed:** A made-up MAC address of almost all zeros no longer makes a device a Xerox printer.
- **Fixed:** An ID of letters and numbers is no longer shown as a device's announced name.

## 1.24.1 - 2026-12-30
- **Changed:** Scans also read the serial number and firmware version of Samsung TVs, and of other devices that give them in their AirPlay announcement.
- **Changed:** The device window also shows the firmware version of Google and Nest speakers.

## 1.24.0 - 2026-12-29
- **New:** Scans read the model of UniFi cameras, consoles and other Ubiquiti devices that give it without a sign-in. The question goes to the whole local network, so it works for devices on the same network as this computer.
- **New:** The device window shows the firmware version of UniFi, Kasa, Roku and Vizio devices and printers that give it without a sign-in.
- **New:** Scans keep the serial number of Roku devices, Vizio TVs and printers that give it without a sign-in. It is in the device window and the exports, and you can add it to the results under Columns.
- **New:** Scans ask Vizio TVs for their model. Before, it was only known when the TV announced itself as a Chromecast.
- **New:** UniFi cameras, consoles, access points and switches get their device type from the model. Before, one whose web page didn't identify it was "Network equipment".
- **Changed:** The app comes with Python 3.14. Python 3.13 no longer gets ready-made security updates for Windows. Because of this, the update downloads the full zip.
- **Changed:** The progress of an update stays in view when you close Settings.
- **Fixed:** The Devices list keeps the last known model of a device that doesn't give it in a later scan.

## 1.23.0 - 2026-12-29
- **New:** "Install update" shows a progress bar: the download with its size and percentage, the backup of your data, and the restart. The black window shows each step, with a bar for copying the files. You see it from the first update after this version.
- **Fixed:** The black window no longer shows error text for browser connections that the app itself ends when it stops or updates.

## 1.22.1 - 2026-12-29
- **Changed:** New theme colors: Rose replaces Orange, Slate replaces Gray, and Green has a clearer shade. A saved Orange or Gray changes to the new one by itself.
- **Changed:** The page background and lines follow the theme color. They had a slight teal tint with every color.
- **Changed:** The theme color "Default" is now named "Teal". It is still the one you start with.

## 1.22.0 - 2026-12-29
- **New:** "Check when the app starts" under Settings, About shows "Update available" beside the version when there is a newer one. It is off until you turn it on.
- **New:** An update that is cut off, for example by a power loss, is undone at the next start. This works for updates from this version on.
- **Changed:** The source on GitHub has a tool that looks for details of your own network before anything is published.
- **Changed:** "Check for updates" shows what is new in every version since yours, not only the newest.
- **Changed:** "Didn't answer" shows custom names, and the search there finds them.
- **Fixed:** After an update, another tab that was still open kept showing the old version. It now loads again when you go to it.
- **Fixed:** The Columns and Export lists went past the edge of a narrow window.
- **Fixed:** "What's new" in the update box had a line that was meant for the GitHub page.

## 1.21.1 - 2026-12-29
- **Changed:** Settings, About is easier to find your way in. The version and "Check for updates" share one box, the changelog is next to "What's new", and the Getting started button is under Help.
- **Changed:** The hint beside "Check for updates" is gone.

## 1.21.0 - 2026-12-29
- **New:** "Check for updates" under Settings, About tells you when a newer version is out and what is new in it. It asks GitHub only when you choose it.
- **New:** "Install update" downloads that version, backs up your data, replaces the app and starts it again. It also replaces Python when a version needs a newer one. If the new version does not start, the old one is put back.

## 1.20.0 - 2026-12-28
- **New:** Buttons above the results count what changed since the last scan, such as "New device" or "Didn't answer". Click one to see only those devices.
- **New:** Compact on Devices shows each device on one line.
- **New:** Once results are showing, the scan form folds up to one line. Choose Change to open it.
- **Changed:** "Since last scan" has clearer names. "New device" means no earlier scan in the profile found it, and "Returned" means it was seen before but not in the last scan. "Was at" is now "Previously at".
- **Changed:** Devices hides My notes until a device has one, and shows a name that is the same as the model only once.
- **Fixed:** The hint in the search box on Devices was cut off.

## 1.19.0 - 2026-12-27
- **New:** "Since last scan" says "Never seen before" for a device that no earlier scan in the profile has found. "New" still means it was not in the last scan.
- **New:** A phone or laptop that changed its made-up MAC address shows which earlier device it is probably the same as. This is a guess from its name, and nothing is merged.
- **Changed:** Every entry in this changelog is labeled "New", "Changed" or "Fixed", for earlier versions too.
- **Changed:** The source on GitHub has two more tools: one checks screens in a hidden browser, one installs a release.
- **Fixed:** A finished scan could be lost when OneDrive or a virus scanner had its file open for a moment. The app now tries again for a few seconds.
- **Fixed:** A damaged settings, corrections or global rules file stopped the app from opening. The app now starts without it, keeps the damaged file and tells you.
- **Fixed:** Checking one address of a device with several made Devices forget its other addresses.
- **Fixed:** A scan deleted during "Check again" could come back.

## 1.18.2 - 2026-12-26
- **Changed:** New features now come first in each version of this changelog.

## 1.18.1 - 2026-12-26
- **Changed:** New features in this changelog are labeled "New", for earlier versions too.

## 1.18.0 - 2026-12-25
- **New:** Free IPs tab: shows which addresses in a location's static range look free, were used before, are in use but not in your list, are listed but never seen, or are reserved.
- **New:** Check addresses on Free IPs tests any address or range before you assign it. Click one in the list to fill it in.
- **New:** Free IPs can be exported to Excel or CSV.

## 1.17.0 - 2026-12-25
- **New:** Settings has a Profile rules section, above Global rules. A profile's own device rules moved there from Profiles, with their own Save button. Your existing rules are unchanged.
- **New:** Devices has a Columns list, like the one on Scan, to choose which columns to show.
- **New:** Export on Devices lets you choose an Excel or a CSV file, as on Scan.
- **New:** Point at an IP or MAC address on Scan or Devices to get a copy icon.
- **New:** You can add a short note to a saved scan in History. It also shows on the scan, in Compare's scan list and in the Excel file.
- **Changed:** On Devices, the order list is labeled "Sort by" and is on its own row with Columns and Export, which is now at the right.
- **Changed:** In the device window, "Save name and notes" is gray until you change the name or the notes, then gets a light fill.
- **Changed:** "Use announced name" (or "Use hostname") is now to the right of the custom name box, and the device window is a little wider.
- **Changed:** The description at the top of Devices fits on one line.

## 1.16.0 - 2026-12-25
- **New:** Drag the bottom edge of the Settings window to change its height. The app remembers it, and a double-click brings back the normal height.
- **Changed:** The normal height of the Settings window is back to what it was before 1.15.1.

## 1.15.1 - 2026-12-25
- **Changed:** The Settings window is taller, so Profiles fits without scrolling when a profile has one location.
- **Changed:** The Save buttons in Settings, and Delete profile, stay at the bottom of the window while you scroll. Save device types moved there from the top.

## 1.15.0 - 2026-12-25
- **Changed:** The top bar, with the tabs, Profile, Settings and Quit, stays in view when you scroll. So do messages such as "Saved."
- **Changed:** The column headings on Scan and Devices stay in view above a long list, with their sorting and filters.
- **Changed:** While a scan runs, its progress and the Stop button stay in view.
- **Changed:** Quit now closes the browser tab as well as the black window, when the app opened the tab. If the browser does not allow it, the "has stopped" message stays.

## 1.14.2 - 2026-12-25
- **New:** For a source download from GitHub, Setup.bat gets the python folder. The full zip already has it.
- **Changed:** Each version is now also on the GitHub Releases page, with its full and app-only zips.

## 1.14.1 - 2026-12-25
- **Changed:** The Save buttons in Settings are gray until you change something in that section, and again after you save.
- **Changed:** The Settings window is taller, so Scan settings fits without scrolling. On a smaller screen, its Save button stays at the bottom of the window.
- **Changed:** Tidied the inside of the app folder: the app's own code moved from `app/pingsweep` to `app/core`. The app looks and works the same.
- **Changed:** The names the app uses internally changed from Ping Sweep to Network Scanner. Quit Network Scanner before you update, and refresh any browser tab still open from the old version.
- **Changed:** If you extract this update over an existing copy, the old `app/pingsweep` folder stays behind. It is unused and safe to delete.

## 1.14.0 - 2026-12-25
- **New:** Filter a scan from its column headings: Manufacturer, Model, Device type, Static or DHCP, Since last scan, Web page and Open ports. You can pick several choices at once.
- **New:** Devices has the same filter in its Device column, for manufacturer, model and device type.
- **Changed:** The lists above the tables for manufacturer, device type and "All devices" are gone, because the column filters cover them.
- **Changed:** Settings, Profiles has one Profile list with a Rename button beside it. Renaming saves right away and leaves your other changes alone.
- **Changed:** "Save as a new profile" asks for the new name.
- **Changed:** The readme and changelog are now README.md and CHANGELOG.md, beside the launcher. The old .txt copies are removed.
- **Changed:** About shows the date the version was built.
- **Changed:** Settings puts each group of settings in its own box, and Delete profile is now apart from the save buttons.
- **Changed:** The browser tab shows the version number.
- **Changed:** On the Scan tab, Range to scan is now below Addresses.
- **Changed:** "My name" for a device is now called "Custom name", including in exports.

## 1.13.0 - 2026-12-25
- **New:** "Open data folder" in About opens it in File Explorer.
- **New:** Appearance has a theme color and a text size.
- **New:** A new install shows Getting started steps on the Scan tab. They go away once you have a saved scan. Settings, About can bring them back.
- **Changed:** New layout for About in Settings, with your files and the manufacturer list side by side. The changelog and readme are easier to read.
- **Changed:** The version number beside the app's name opens About.
- **Changed:** When a message mentions a section of Settings, select it to go there.
- **Changed:** Settings marks Profiles when a profile file has a problem, and Manufacturers when the list is more than six months old.

## 1.12.1 - 2026-12-25
- **Changed:** Thin lines group the sections in Settings.
- **Fixed:** "Certificate verify failed" when updating the manufacturer list. If the website can't be confirmed at first, the app now asks Windows to check it, as a browser would. A website Windows doesn't trust is still refused.

## 1.12.0 - 2026-12-23
- **New:** Settings, Backup lists your backups and can restore, download and delete them. They are kept in a backups folder beside the data folder. Restoring backs up your current data first. "Restore from a file" uses a backup from elsewhere.
- **Changed:** Built-in rules shows each rule on its own line again, so you can see what each one looks for and where. Rules for the same device type still share one name.
- **Changed:** The Profile section of Settings is now called Profiles.

## 1.11.0 - 2026-12-23
- **New:** The location follows your network. When you move to another building with the app open, the location changes to match when you return to the app. A location you pick or a range you type is kept until you move again.
- **New:** If your network belongs to a location in another profile, the Scan tab says so and has a button to switch to it.
- **New:** Settings has Global rules, your own device rules for every profile. "Make a rule" on a device can save to them, instead of a copy in each profile.
- **Changed:** If your network changed just before you choose Start scan, the app asks which location to scan.
- **Changed:** "All" replaces "Both". It scans the location's whole block, or its static and DHCP ranges together if no block is entered. It is chosen when the app starts and when the location or profile changes.
- **Changed:** "Custom" is now only for a range you type. It starts from the range on screen.
- **Changed:** Built-in rules shows each device type once, so renaming a type changes every rule for it. The Extron switcher row lists every model it looks for.
- **Changed:** Epson, Panasonic, Sharp, NEC and Sony devices that answer PJLink are now named as projectors or displays, and HP and Epson devices that offer printing as printers.
- **Changed:** In Settings, Scan settings comes right after Profile.
- **Changed:** Your computer's own address now counts when matching a location, so a location is also found from a smaller network inside its DHCP range or whole block.

## 1.10.0 - 2026-12-23
- **Changed:** The app no longer comes with any one site's locations or device rules. New installs start with an empty profile named General. Your own profiles stay as they are in the data folder.
- **Changed:** Example addresses and file names are general ones.

## 1.9.0 - 2026-12-23
- **New:** Settings has an About section with the version, what is new in it, where your data is kept, the readme and the full changelog. "Copy details" copies the version and computer details.

## 1.8.0 - 2026-12-23
- **New:** "Export to Excel" on the Devices page saves every device in the profile, with your names, notes, and first and last seen dates.
- **New:** "Fill in empty DHCP ranges" in a profile's settings uses the rest of each whole block after the static range. Nothing is saved until you save the profile.
- **Changed:** Choosing Custom no longer shows a note about the whole block coming from the old script.

## 1.7.0 - 2026-12-23
- **Changed:** Scans are kept in a folder for each profile, inside data\scans. Earlier scans move there the first time this version starts. Renaming a profile renames its folder. Versions before 1.7.0 can't see scans in these folders.

## 1.6.2 - 2026-12-23
- **New:** "Hide randomized MACs" on the Devices page leaves out phones and tablets that use a made-up MAC address. Ones with a name or notes stay, and scans still save them.
- **Changed:** UniFi Protect cameras and UniFi consoles have their own device types, also in scans you already saved.
- **Changed:** Shows the model of Samsung TVs, and of printers that announce it.
- **Changed:** Renaming a profile also renames its file in data\profiles. Its scans, devices, names and rules stay with it.

## 1.6.1 - 2026-12-23
- **Changed:** A device that announces no name offers its hostname instead, as "Use hostname" under "My name".
- **Fixed:** TP-Link Deco and Archer devices are "Network equipment" again, not Kasa or Tapo smart home devices. This also corrects scans you already saved.

## 1.6.0 - 2026-12-23
- **New:** Drag a column heading to move the column, in scan results and on the Devices page. The order is remembered. "Reset columns" puts order and widths back.
- **New:** "Use announced name" in a device's window fills in "My name" with the name the device gives itself.
- **Changed:** Model comes right after the manufacturer, also in Excel and CSV exports.
- **Changed:** Asks Kasa, Tapo, Google and Nest devices for their name and model in more ways, including one question to the whole local network. With any addresses to skip on that network, the network-wide question is not asked.
- **Changed:** Shows the product name and model number of Rokus, such as "Roku Express 4K+ (3941X2)", also for ones with another company's network chip.
- **Changed:** Click a TP-Link, Google or Roku device to see whether it answered. Kasa and Tapo devices are recognized even when they give no exact model.
- **Fixed:** A device opened from the Devices page no longer shows "undefined".
- **Fixed:** A computer running Spotify is no longer named "Spotify Desktop Launcher". Its own name is shown, also in scans you already saved.

## 1.5.0 - 2026-12-23
- **New:** Recognizes TP-Link Kasa and Tapo switches, plugs, lights, cameras and hubs, and shows their model. Older ones also give the name you chose in the Kasa app. The app only asks TP-Link devices, only reads, and never signs in.
- **New:** Filter by manufacturer in scan results and on the Devices page. Different registered names of one maker are grouped together.
- **Changed:** Shows the model of Google Nest speakers and displays, Chromecasts and other Google Cast devices.

## 1.4.1 - 2026-12-23
- **New:** Click a column heading on the Devices page to sort by it. Click again to reverse the order.
- **Changed:** Clearer layout for starting a scan: location first, then addresses and range, then a note on what will be scanned, then "Start scan". Warnings have their own line.
- **Changed:** When a location has no DHCP range, no static range or neither, a link beside the address choices opens Settings at the right box.
- **Changed:** The range, time and comparison under a scan's title are on separate lines, and "Scanning now" or "Stopped early" is beside the title.
- **Changed:** On the Devices page, names you have given are in the normal text color, so they stand out from "Add a name".
- **Changed:** Press Enter to save a device's name, or Ctrl+Enter from its notes. "Add a name" puts the cursor in the name box.
- **Fixed:** Saving a profile no longer changes the location you had chosen.

## 1.4.0 - 2026-12-23
- **New:** Addresses to skip: each profile can list addresses or ranges that a scan never contacts. Listed devices at those addresses are not called missing.
- **New:** Scan speed: choose Gentle, Normal or Thorough in Scan settings to fill in the numbers. You can still change each one.
- **New:** Reset to defaults in Scan settings.
- **New:** A "?" beside each scan setting explains what it does, when to change it and a suggested value.
- **Changed:** "Since last scan" also says when nothing changed: "No change", or "Same IP" when a MAC address could not be read.
- **Changed:** The tabs at the top have icons and outlines, and the open tab is filled in.
- **Changed:** "Start scan" has its own line below the range and its note.
- **Changed:** The "Thorough scan" box on the Scan tab moved to Scan settings as "Check silent addresses once more". The Thorough speed turns it on.

## 1.3.0 - 2026-12-23
- **Changed:** Better device types from hostnames: Crestron transmitters, receivers and graphics engines, Epson projectors named PROJ, and Extron switchers named SW4 or SW6.
- **Changed:** Recognizes many more makers: home routers, phones, TVs, audio, headsets, watches, robot vacuums, garage doors, control systems, assistive listening, and more computers.
- **Changed:** Devices that only show who made their Wi-Fi chip now say so.
- **Changed:** First seen and last seen include the time when the date is today.
- **Fixed:** Motorola phones are no longer called computers, and "SMART Technologies" no longer matches companies with similar names.

## 1.2.0 - 2026-12-23
- **New:** See every built-in device rule under Settings, Built-in rules, with a search box. Change what a rule calls a device, or go back to the original. Changes apply to every profile and are kept when the app is updated.
- **New:** "Make a rule" on a device turns something the scan found, such as its hostname or page title, into a device rule. It shows which devices the rule covers before you save it.
- **New:** Filter the scan results by device type, and History by profile.
- **New:** Settings, Backup saves all your data in one zip file.
- **Changed:** History shows which profile each scan belongs to.
- **Changed:** Columns with nothing in them are hidden. Tick one under Columns to keep it.
- **Changed:** The browser tab shows how far a scan is.
- **Changed:** "Range" in the scan results is now "Static or DHCP", and "Correct the manufacturer" is now "Set maker by MAC".
- **Changed:** "Building" is now called "Location", so it also fits a home or a single room.
- **Changed:** Choose which profile to edit under Settings, Profile, without changing the profile you scan with.
- **Changed:** The app-only download includes the readme and changelog when they changed.
- **Fixed:** Renaming a profile no longer breaks the comparison with its earlier scans.

## 1.1.0 - 2026-12-23
- **New:** Devices page: every device seen, with first and last seen dates.
- **New:** Give devices your own names and notes. They follow the MAC address and are included in exports.
- **New:** "Check again" rescans a single device.
- **New:** Columns in the scan results and on the Devices page can be resized. The widths are remembered and can be reset.
- **New:** Choose Light, Dark or Use system setting under Settings, Appearance.
- **Changed:** Faster scans. On your own network the app asks for MAC addresses first, reads details from many devices at once, and checks ports together.
- **Changed:** Addresses that stay silent on your own network are checked again automatically, so the faster scan does not miss slow devices.
- **Changed:** The manufacturer list shows what would be added, renamed or removed, and which of your devices would change, before you apply it. Updates can be undone.
- **Changed:** Compare shows when a listed device that did not answer was last seen.
- **Changed:** Results and History show how long each scan took.
- **Changed:** Settings opens as a popup from the cog at the top right, and warns before closing with unsaved changes.

## 1.0.1 - 2026-12-21
- **New:** Reads the names devices announce on the network (Bonjour and UPnP), such as "Living Room TV", with their maker and model when they give one. Shown in a new Announced name column.
- **Changed:** Renamed from Ping Sweep to Network Scanner, including the .bat file, the readme and the names of exported files. Profiles, settings and saved scans are not affected.
- **Changed:** Recognizes home devices again: Google/Nest, Amazon, Ecobee, Wemo, Wyze, smart lighting, Tuya, Nintendo, PlayStation and more.
- **Changed:** Recognizes common campus devices: desk phones, intercoms and paging, door access, building and heating controls, clocks, payment and card terminals, barcode scanners, label printers, UPS units, servers and more.

## 1.0.0 - 2026-12-21
First version. Replaces the two earlier PingSweep scripts.
- One app for every site, with a profile for each.
- Results appear in the app as they are found, with search, filters, sorting and a choice of columns. Export to Excel or CSV.
- Scans static, DHCP, both or any custom range. DHCP ranges start blank.
- Finds devices that ignore ping when you are on the same network.
- Reads device web pages that ask for a login, Extron and other service greetings, and PJLink projector names and models.
- Compares a scan with the master Excel list without changing it, and exports missing details and undocumented devices.
- Saves every scan and shows what changed since the last one.
- MAC manufacturer list now includes the smaller IEEE blocks, can be updated from the internet, and accepts your own corrections. The AWIND prefix is already set to Crestron AirMedia.

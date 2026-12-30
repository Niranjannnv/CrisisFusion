# Map data

`alappuzha_places.json` holds the named places of Alappuzha district: villages, temples, churches, mosques, schools, hospitals, post offices, bridges, jetties, stations, markets, hostels, beaches and dams.

© OpenStreetMap contributors. The file is a selection from [OpenStreetMap](https://www.openstreetmap.org/copyright) and stays under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). If you change and share it, keep this credit and licence.

Do not edit the file by hand. To make it again, with `.venv` switched on:

- `python -m workers.map_data download` gets a new copy. It needs the internet, and is free.
- `python -m workers.map_data load` copies the file into the database.

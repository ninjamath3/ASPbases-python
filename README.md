# GLC_FCS30D Data Processing for Mobile Game

This repository contains scripts and tools to process the **GLC_FCS30D dataset** in order to create bases for my mobile game. It allows analysis of landscape composition and supports data-driven game mechanics. The entire workflow is automated to facilitate data processing and visualization.

---

## About the Dataset

The **GLC_FCS30D dataset** ([Zenodo link](https://zenodo.org/records/8239305)) is a global land cover dataset at 30-meter resolution. 
It provides detailed information on land cover types, which can be used to analyze landscapes, terrain features, and ecosystem composition. 
This dataset serves as the foundation for generating realistic bases and environments for my mobile game.

## Features

* **Automatic Data Processing:** All scripts are designed to process the dataset automatically, from downloading to generating structured outputs. 
* **Download via Python:** The dataset can be downloaded directly through the provided Python scripts using the included JSON archive. [download data](https://github.com/ninjamath3/ASPbases-python/blob/main/downloadData.py)
* **TIFF File Exploration:** Explore the structure of the TIFF files to understand landscape data. [explore tiff structure](https://github.com/ninjamath3/ASPbases-python/blob/main/getFileStructure.py)
* **Map Generation:** Generate maps to visually verify the processed results and base compositions. [verify data](https://github.com/ninjamath3/ASPbases-python/blob/main/verifyBases.py)
* **Game Base Creation:** Extract and structure relevant landscape data to build bases and analyze the surrounding environment for gameplay mechanics. [create bases](https://github.com/ninjamath3/ASPbases-python/blob/main/getJsonBases.py)

## Technologies Used

* Python (requests, pandas, rasterio, geopandas)
* JSON and CSV for structured data storage
* TIFF file handling for landscape data
* Automated workflows for reproducible data processing

---

## Notes

* This repository is part of an ongoing mobile game project and is focused on **data preparation and analysis**.
* All scripts are designed to be **automated**, reducing manual intervention and allowing easy updates as the dataset or game requirements evolve.
* The code can be reused or adapted for other projects involving GLC_FCS30D or similar geospatial datasets.

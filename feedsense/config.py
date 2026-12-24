"""Shared constants. The wavelength grid is that of an (imaginary) low-cost handheld NIR sensor: 128 channels, 900-1700 nm."""
import numpy as np

N_CHANNELS = 128
WAVELENGTHS = np.linspace(900.0, 1700.0, N_CHANNELS)

SG_WINDOW, SG_POLY, SG_DERIV = 15, 2, 1          # Savitzky-Golay 1st derivative after SNV

TARGETS = ["moisture", "cp", "ndf", "adf", "ash", "ee", "me"]
TARGET_LABELS = {"moisture": "Moisture (% as-fed)", "cp": "Crude protein (% DM)", "ndf": "NDF fibre (% DM)", "adf": "ADF fibre (% DM)",
                 "ash": "Ash / minerals (% DM)", "ee": "Fat (% DM)", "me": "Energy ME (MJ/kg DM)"}
ADULT_CLASSES = ["pure", "urea", "sand", "both"]
VISION_CLASSES = ["ok", "mould", "spoiled"]

FEED_TYPES = ["maize_silage", "grass_silage", "green_fodder", "paddy_straw", "wheat_bran", "cottonseed_cake", "mustard_cake", "cattle_feed", "maize_grain"]
SILAGE_TYPES = {"maize_silage", "grass_silage"}

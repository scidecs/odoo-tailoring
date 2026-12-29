# -*- coding: utf-8 -*-
"""Common garments to start with. Every shop changes them, so there are no prices here."""

MEASURES = [
    ("Length", "From the shoulder point down to where the garment ends"), ("Shoulder", "Across the back, from bone to bone"),
    ("Chest", "Around the fullest part, tape level"), ("Waist", "Around the narrowest part, or where it is worn"),
    ("Hip", "Around the fullest part"), ("Sleeve", "From the shoulder bone to the wrist"), ("Upper Arm", "Around the fullest part"),
    ("Wrist", "Around the wrist bone, with room for a watch"), ("Neck", "Around the base, one finger inside the tape"),
    ("Front Neck Depth", "From the shoulder down to the neckline"), ("Back Neck Depth", "From the shoulder down the back"),
    ("Bust Point", "From the shoulder to the bust point"), ("Under Bust", "Around the ribs under the bust"), ("Armhole", "Around the arm at the shoulder"),
    ("Thigh", "Around the fullest part"), ("Knee", "Around the knee"), ("Bottom", "Around the hem"), ("Rise", "From the waist in front, through the legs, to the waist behind"),
    ("Inside Leg", "From the crotch to the hem"), ("Outside Length", "From the waist to the hem"), ("Slit", "Length of the side opening"), ("Flare", "Around the hem of a skirt")]

DESIGNS = {
    "Collar": ["Classic", "Spread", "Button-down", "Band"], "Cuff": ["One button", "Two buttons", "French"], "Pocket": ["None", "One", "Two"],
    "Fit": ["Regular", "Slim", "Loose"], "Front": ["Flat", "One pleat", "Two pleats"], "Side Pocket": ["Slanted", "Straight"],
    "Lapel": ["Notch", "Peak", "Shawl"], "Vent": ["Centre", "Two sides", "None"], "Lining": ["Half", "Full", "None"],
    "Neck": ["Round", "V", "Square", "Boat", "Halter"], "Back": ["Plain", "Open with string", "Zip", "Hooks"],
    "Sleeve Style": ["Sleeveless", "Short", "Elbow", "Full"], "Opening": ["Front buttons", "Side", "Hidden buttons"], "Button": ["Plain", "Metal", "Covered in fabric"]}

# name, for, measurements (the first four are needed), designs, metres, trial, embroidery
GARMENTS = [
    ("Shirt", "men", ["Length", "Chest", "Shoulder", "Sleeve", "Waist", "Hip", "Neck", "Wrist", "Upper Arm"], ["Collar", "Cuff", "Pocket", "Fit"], 2.25, False, False),
    ("Trousers", "men", ["Outside Length", "Waist", "Hip", "Inside Leg", "Thigh", "Knee", "Bottom", "Rise"], ["Front", "Side Pocket", "Fit"], 1.3, False, False),
    ("Suit, 2 Piece", "men", ["Length", "Chest", "Shoulder", "Sleeve", "Waist", "Hip", "Neck", "Wrist", "Outside Length", "Inside Leg", "Thigh", "Bottom"], ["Lapel", "Vent", "Lining", "Fit"], 3.25, True, False),
    ("Sherwani", "men", ["Length", "Chest", "Shoulder", "Sleeve", "Waist", "Hip", "Neck", "Wrist", "Upper Arm"], ["Opening", "Button", "Lining"], 3.5, True, True),
    ("Kurta", "men", ["Length", "Chest", "Shoulder", "Sleeve", "Neck", "Hip", "Wrist", "Slit"], ["Collar", "Sleeve Style", "Pocket"], 2.75, False, False),
    ("Blouse", "women", ["Length", "Chest", "Shoulder", "Under Bust", "Waist", "Bust Point", "Front Neck Depth", "Back Neck Depth", "Armhole", "Sleeve", "Upper Arm"], ["Neck", "Back", "Sleeve Style", "Lining"], 1.0, True, True),
    ("Dress", "women", ["Length", "Chest", "Waist", "Hip", "Shoulder", "Sleeve", "Armhole", "Front Neck Depth", "Flare"], ["Neck", "Back", "Sleeve Style", "Lining"], 3.0, True, False),
    ("Uniform Set", "all", ["Length", "Chest", "Waist", "Outside Length", "Shoulder", "Sleeve", "Hip"], ["Fit"], 2.5, False, False)]

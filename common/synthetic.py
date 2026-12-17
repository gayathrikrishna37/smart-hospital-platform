"""Synthetic data only (fixed seed). All people below are fictional."""
import random

rng = random.Random(42)

FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Ananya", "Vihaan", "Isha", "Arjun", "Saanvi", "Reyansh",
         "Tara", "Ishaan", "Kavya", "Dev", "Nila", "Aditya", "Riya", "Neel", "Zara"]
LAST = ["Sharma", "Iyer", "Menon", "Rao", "Kapoor", "Nair", "Das", "Pillai", "Verma", "Reddy", "Bose", "Joshi"]
INSURERS = ["CareShield (mock)", "MediSure (mock)", "HealthFirst (mock)", None]

PATIENTS = []
for i in range(20):
    fn, ln = FIRST[i], rng.choice(LAST)
    PATIENTS.append({
        "id": f"P-{1001 + i}", "first_name": fn, "last_name": ln,
        "dob": f"{rng.randint(1950, 2015)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
        "gender": rng.choice(["female", "male"]), "phone": f"+91-90000-{10000 + i * 37:05d}",
        "email": f"{fn.lower()}.{ln.lower()}@example.test", "address": f"{rng.randint(1, 200)} Synthetic Lane, Demo City",
        "blood_group": rng.choice(["A+", "B+", "O+", "AB+", "O-", "A-"]),
        "insurance_provider": INSURERS[i % 4], "insurance_id": f"POL-{900000 + i}" if INSURERS[i % 4] else None,
    })

DEPARTMENTS = [
    ("general-medicine", "General Medicine", "Everyday illnesses, fevers, check-ups and chronic disease care.", "stethoscope", "Block A, Floor 1"),
    ("cardiology", "Cardiology", "Heart health, ECG, echo and preventive cardiology.", "heart", "Block B, Floor 2"),
    ("dermatology", "Dermatology", "Skin, hair and nail conditions, allergies and cosmetic care.", "sparkle", "Block A, Floor 2"),
    ("orthopaedics", "Orthopaedics", "Bones, joints, sports injuries and physiotherapy.", "bone", "Block C, Floor 1"),
    ("paediatrics", "Paediatrics", "Care for newborns, children and adolescents, vaccinations.", "baby", "Block D, Floor 1"),
    ("neurology", "Neurology", "Brain, spine and nerve disorders, headache and stroke clinic.", "brain", "Block B, Floor 3"),
    ("ent", "ENT", "Ear, nose and throat, hearing and sinus care.", "ear", "Block A, Floor 3"),
    ("obstetrics-gynaecology", "Obstetrics & Gynaecology", "Women's health, pregnancy and maternity care.", "flower", "Block D, Floor 2"),
    ("emergency", "Emergency & Trauma", "24x7 emergency care, trauma and critical care.", "siren", "Ground Floor, Gate 1"),
]

DOCTORS = [
    ("D-01", "Dr. Nisha Varghese", "general-medicine", "MBBS, MD (Internal Medicine)", 14, 600, 4.8),
    ("D-02", "Dr. Farhan Qureshi", "general-medicine", "MBBS, DNB", 9, 500, 4.6),
    ("D-03", "Dr. Leela Krishnan", "cardiology", "MBBS, MD, DM (Cardiology)", 18, 1200, 4.9),
    ("D-04", "Dr. Sameer Kulkarni", "cardiology", "MBBS, DNB (Cardiology)", 11, 1000, 4.7),
    ("D-05", "Dr. Ritu Malhotra", "dermatology", "MBBS, MD (Dermatology)", 12, 800, 4.8),
    ("D-06", "Dr. Joseph Mathew", "dermatology", "MBBS, DVD", 7, 700, 4.5),
    ("D-07", "Dr. Arvind Shetty", "orthopaedics", "MBBS, MS (Ortho)", 16, 900, 4.7),
    ("D-08", "Dr. Pooja Hegde", "paediatrics", "MBBS, MD (Paediatrics)", 10, 700, 4.9),
    ("D-09", "Dr. Vikram Sethi", "neurology", "MBBS, MD, DM (Neurology)", 20, 1300, 4.8),
    ("D-10", "Dr. Anjali Rao", "ent", "MBBS, MS (ENT)", 8, 650, 4.6),
    ("D-11", "Dr. Shalini Gupta", "obstetrics-gynaecology", "MBBS, MS (OBG)", 15, 900, 4.9),
    ("D-12", "Dr. Karan Bedi", "emergency", "MBBS, MEM", 9, 1000, 4.7),
]

USERS = [  # username, role, display name, patient_id, doctor_id   (password for all: Pass@123)
    ("patient", "patient", "Aarav (patient)", "P-1001", None),
    ("patient2", "patient", "Diya (patient)", "P-1002", None),
    ("reception", "receptionist", "Front Desk", None, None),
    ("doctor", "doctor", "Dr. Nisha Varghese", None, "D-01"),
    ("derma", "doctor", "Dr. Ritu Malhotra", None, "D-05"),
    ("nurse", "nurse", "Nurse Priya", None, None),
    ("lab", "lab_technician", "Lab Tech Imran", None, None),
    ("pharmacist", "pharmacist", "Pharmacist Asha", None, None),
    ("billing", "billing_officer", "Billing Officer Ravi", None, None),
    ("admin", "admin", "Hospital Administrator", None, None),
    ("sre", "sre", "On-call SRE", None, None),
]

ALLERGIES = {"P-1001": [("Penicillin", "Rash, hives", "high")], "P-1002": [("Sulfonamides", "Rash", "moderate")],
             "P-1003": [("Aspirin / NSAIDs", "Wheezing", "high")], "P-1004": [("Peanuts", "Anaphylaxis", "high")]}

DRUGS = [  # id, name, generic, category, class, price, stock, reorder, strength_mg, max_daily_mg
    ("DR-001", "Paracetamol 500mg", "paracetamol", "analgesic", "analgesic", 2.0, 900, 200, 500, 4000),
    ("DR-002", "Amoxicillin 500mg", "amoxicillin", "antibiotic", "penicillin", 8.5, 300, 100, 500, 3000),
    ("DR-003", "Ibuprofen 400mg", "ibuprofen", "analgesic", "nsaid", 3.0, 400, 100, 400, 2400),
    ("DR-004", "Aspirin 75mg", "aspirin", "cardiac", "nsaid", 1.5, 500, 150, 75, 325),
    ("DR-005", "Warfarin 5mg", "warfarin", "cardiac", "anticoagulant", 6.0, 120, 50, 5, 10),
    ("DR-006", "Metformin 500mg", "metformin", "diabetes", "biguanide", 2.5, 600, 150, 500, 2550),
    ("DR-007", "Atorvastatin 10mg", "atorvastatin", "cardiac", "statin", 5.0, 350, 100, 10, 80),
    ("DR-008", "Clarithromycin 500mg", "clarithromycin", "antibiotic", "macrolide", 18.0, 60, 50, 500, 1000),
    ("DR-009", "Co-trimoxazole 960mg", "sulfamethoxazole-trimethoprim", "antibiotic", "sulfonamide", 4.0, 200, 60, 960, 1920),
    ("DR-010", "Cetirizine 10mg", "cetirizine", "antihistamine", "antihistamine", 1.8, 800, 150, 10, 10),
    ("DR-011", "Omeprazole 20mg", "omeprazole", "gastro", "ppi", 3.2, 450, 120, 20, 40),
    ("DR-012", "Amlodipine 5mg", "amlodipine", "cardiac", "ccb", 2.8, 55, 60, 5, 10),
    ("DR-013", "Salbutamol Inhaler", "salbutamol", "respiratory", "bronchodilator", 140.0, 40, 20, 0, 0),
    ("DR-014", "Insulin Glargine 100IU", "insulin glargine", "diabetes", "insulin", 650.0, 25, 15, 0, 0),
]

LAB_TESTS = [  # code, name, group, unit, low, high, crit_low, crit_high, price
    ("HB", "Haemoglobin", "haematology", "g/dL", 12.0, 16.0, 7.0, 20.0, 150),
    ("WBC", "White Blood Cells", "haematology", "x10^9/L", 4.0, 11.0, 2.0, 30.0, 150),
    ("PLT", "Platelets", "haematology", "x10^9/L", 150, 400, 50, 1000, 150),
    ("GLU", "Fasting Glucose", "biochemistry", "mg/dL", 70, 100, 40, 400, 120),
    ("K", "Potassium", "biochemistry", "mmol/L", 3.5, 5.1, 2.5, 6.5, 200),
    ("NA", "Sodium", "biochemistry", "mmol/L", 135, 145, 120, 160, 200),
    ("CREAT", "Creatinine", "biochemistry", "mg/dL", 0.6, 1.2, 0.2, 5.0, 220),
    ("ALT", "ALT (SGPT)", "biochemistry", "U/L", 7, 56, 0, 1000, 250),
    ("HBA1C", "HbA1c", "biochemistry", "%", 4.0, 5.6, 3.0, 14.0, 450),
    ("TSH", "TSH", "endocrine", "mIU/L", 0.4, 4.0, 0.01, 50, 400),
    ("CRP", "C-Reactive Protein", "immunology", "mg/L", 0, 5, 0, 300, 350),
    ("TROP", "Troponin I", "cardiac", "ng/mL", 0, 0.04, 0, 0.4, 900),
]

WARDS = [("W-GEN-A", "General Ward A", "general", "1", 2000, 12), ("W-GEN-B", "General Ward B", "general", "1", 2000, 10),
         ("W-ICU", "Intensive Care Unit", "icu", "2", 12000, 6), ("W-PVT", "Private Rooms", "private", "3", 6000, 8),
         ("W-PED", "Paediatric Ward", "paediatric", "2", 2500, 6)]

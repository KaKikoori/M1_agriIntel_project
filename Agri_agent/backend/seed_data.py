import random
from datetime import datetime, timedelta
from database.connection import SessionLocal
from database import models


def seed_mock_data():
    print("🌱 Starting mock data generation...")

    # 1. Connect to database
    db = SessionLocal()

    # 2. Get the target user (default: first user in database)
    user = db.query(models.User).first()
    if not user:
        print("❌ Error: no user found in database. Please register an account in the frontend first.")
        db.close()
        return

    user_id = user.id
    print(f"👤 Generating data for user ID: {user_id} ({user.email})")

    # 3. Prepare random mock corpus
    plants = ["Greenhouse Tomato", "Balcony Strawberry", "Field Rice", "Orchard Apple Tree", "Highland Blueberry", "Greenhouse Cucumber", "Succulent"]
    diseases = ["Powdery Mildew", "Downy Mildew", "Gray Mold", "Leaf Spot", "Anthracnose", "Aphid Infestation", "Nutrient Deficiency (Potassium)"]
    weather_contexts = [
        "Past 7 days weather: average 22.5°C, total rainfall 12.0mm. Relatively humid.",
        "Past 7 days weather: average 28.1°C, total rainfall 0.0mm. Hot and dry.",
        "Past 7 days weather: average 18.5°C, total rainfall 45.2mm. Continuous rainy period."
    ]

    # 4. Generate 30 random records
    records_to_create = 30
    for i in range(records_to_create):
        # Core: generate a random timestamp within the past 7 days
        days_ago = random.randint(0, 6)
        hours_ago = random.randint(0, 23)
        minutes_ago = random.randint(0, 59)
        random_date = datetime.now() - timedelta(days=days_ago, hours=hours_ago, minutes=minutes_ago)

        plant = random.choice(plants)
        disease = random.choice(diseases)
        confidence = random.randint(85, 99)

        # Build one mock diagnosis record
        mock_diag = models.Diagnosis(
            user_id=user_id,
            image_urls=[],  # Use empty list for mock data; frontend has placeholder fallback
            latitude=34.0 + random.uniform(-1, 1),  # Random coordinates
            longitude=108.0 + random.uniform(-1, 1),
            weather_context=random.choice(weather_contexts),
            plant_species=plant,
            disease=disease,
            confidence=f"{confidence}%",
            analysis=f"AI visual analysis detected typical lesion features of [{disease}] on leaves or fruits of [{plant}]. Combined with recent weather context, this disease can spread rapidly under the current temperature and humidity conditions, and is likely in the early-outbreak stage.",
            action=f"1. Immediately remove and destroy leaves/fruits showing [{disease}] symptoms.\n2. Improve ventilation and light exposure to reduce humidity.\n3. Apply a targeted broad-spectrum fungicide/insecticide and re-check after 3 days.",
            created_at=random_date  # Force historical timestamp
        )
        db.add(mock_diag)

    # 5. Commit and save to database
    try:
        db.commit()
        print(f"✅ Success! Inserted {records_to_create} mock diagnosis records into the database.")
        print("🚀 Refresh the frontend dashboard to view the result.")
    except Exception as e:
        db.rollback()
        print(f"❌ Database write failed: {e}")
    finally:
        db.close()


if __name__ == "__main__":
    seed_mock_data()

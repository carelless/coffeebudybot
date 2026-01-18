from database import get_all_reports, get_location_stats, get_all_locations

# Проверить все локации
print("📍 ЛОКАЦИИ В БД:")
locations = get_all_locations()
for loc in locations:
    print(f"  - {loc.name}")

print("\n" + "="*50 + "\n")

# Проверить все отчеты
print("📋 ВСЕ ОТЧЕТЫ:")
reports = get_all_reports()
for r in reports:
    print(f"  #{r.id} | {r.location.name} | {r.total_cost:.2f} ₽ | {r.created_at}")

print("\n" + "="*50 + "\n")

# Статистика по локации
print("📊 СТАТИСТИКА ПО ЛОКАЦИИ 'Фучика 68':")
stats = get_location_stats("Фучика 68")
for key, value in stats.items():
    print(f"  {key}: {value}")

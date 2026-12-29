from django.db import migrations

ESTABLISHMENTS = [
    {
        "name": "Львівська майстерня шоколаду",
        "type": "restaurant_cafe",
        "city": "Львів",
        "address": "вул. Сербська, 3",
        "description": "Кав'ярня-крамниця шоколаду в центрі Львова.",
        "phone": "+380504306033",
        "website": "",
    },
    {
        "name": "Салютем",
        "type": "medical_facility",
        "city": "Вінниця",
        "address": "вул. Замостянська, 13",
        "description": "Приватний медичний центр.",
        "phone": "0800338008",
        "website": "https://www.salutem.ua",
    },
    {
        "name": "VET24",
        "type": "veterinary_clinic",
        "city": "Київ",
        "address": "вул. Ревуцького, 6",
        "description": "Ветеринарна клініка: терапія, хірургія, вакцинація, УЗД та рентген.",
        "phone": "+380963242112",
        "website": "https://vet24.com.ua",
    },
    {
        "name": "УніВет",
        "type": "veterinary_clinic",
        "city": "Київ",
        "address": "вул. Микільсько-Слобідська, 6К",
        "description": "Ветеринарна клініка для котів, собак та екзотичних тварин.",
        "phone": "+380673238055",
        "website": "https://univet.com.ua",
    },
    {
        "name": "СТО АІС",
        "type": "auto_service",
        "city": "Київ",
        "address": "вул. Павла Усенка, 8",
        "description": "Автосервіс з діагностикою та обслуговуванням легкових авто.",
        "phone": "+380503252519",
        "website": "https://sto.kiev-dneprovsky.ais.ua",
    },
    {
        "name": "СТО Аверс Центр",
        "type": "auto_service",
        "city": "Київ",
        "address": "вул. Архітектора Вербицького, 1",
        "description": "Станція технічного обслуговування автомобілів.",
        "phone": "+380445646002",
        "website": "https://sto-avers.com.ua",
    },
    {
        "name": "PIED-DE-POULE",
        "type": "beauty_salon",
        "city": "Київ",
        "address": "Бессарабська площа, 7",
        "description": "Салон краси: перукарські послуги, манікюр, косметологія та візаж.",
        "phone": "+380671654545",
        "website": "https://p-de-p.com",
    },
    {
        "name": "Салон краси ІРІС",
        "type": "beauty_salon",
        "city": "Київ",
        "address": "вул. Василя Стуса, 35/37",
        "description": "Салон краси з перукарями, нігтьовим сервісом і косметологічним кабінетом.",
        "phone": "+380674287331",
        "website": "https://iris-salon.kiev.ua",
    },
    {
        "name": "Готель «Жорж»",
        "type": "hotel",
        "city": "Львів",
        "address": "площа Міцкевича, 1",
        "description": "Історичний готель у центрі Львова.",
        "phone": "+380322326236",
        "website": "https://georgehotel.com.ua",
    },
    {
        "name": "Готель «Україна»",
        "type": "hotel",
        "city": "Київ",
        "address": "алея Героїв Небесної Сотні, 4",
        "description": "Готель у центрі Києва біля Майдану Незалежності.",
        "phone": "+380442790347",
        "website": "https://ukraine-hotel.kiev.ua",
    },
]


def add_establishments(apps, schema_editor):
    City = apps.get_model("places", "City")
    Establishment = apps.get_model("places", "Establishment")
    for data in ESTABLISHMENTS:
        fields = dict(data)
        # One already added in the admin panel stays as it is
        Establishment.objects.get_or_create(
            name=fields.pop("name"),
            city=City.objects.get(name=fields.pop("city")),
            address=fields.pop("address"),
            defaults=fields,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("places", "0005_review"),
    ]

    operations = [
        # Undoing it deletes nothing: users' reviews would be deleted too
        migrations.RunPython(add_establishments, migrations.RunPython.noop),
    ]

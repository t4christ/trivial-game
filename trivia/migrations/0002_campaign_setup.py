from django.db import migrations

# As listed by the Akwa Ibom State Independent Electoral Commission. Staff can edit them in Settings.
WARDS = (['Etinan Urban %d' % n for n in range(1, 6)]
         + ['Northern Iman %d' % n for n in range(1, 3)]
         + ['Southern Iman %d' % n for n in range(1, 6)])

# Payout, SMS and clean-up jobs of the games this version replaces. The scheduler keeps its own
# copy of them in the database, so removing them from settings would not stop them.
OLD_TASKS = ['recharge_airtime', 'recharge_airtime_level', 'recharge_taptap', 'taptap_sms', 'delete_airtime', 'delete_game']


def setup(apps, schema_editor):
    Ward, GameMode = apps.get_model('trivia', 'Ward'), apps.get_model('trivia', 'GameMode')
    for name in WARDS:
        Ward.objects.get_or_create(name=name)
    for order, (slug, count, reward) in enumerate([('easy', 5, 100), ('medium', 10, 500), ('hard', 15, 1000)]):
        GameMode.objects.get_or_create(slug=slug, defaults={
            'order': order, 'seconds': 60, 'reward': reward, slug + '_count': count})
    apps.get_model('trivia', 'Campaign').objects.get_or_create(pk=1)
    apps.get_model('django_celery_beat', 'PeriodicTask').objects.filter(task__in=OLD_TASKS).update(enabled=False)


class Migration(migrations.Migration):
    dependencies = [
        ('trivia', '0001_initial'),
        ('django_celery_beat', '0019_alter_periodictasks_options'),
    ]
    operations = [migrations.RunPython(setup, migrations.RunPython.noop)]

from django.db import migrations


def populate_pyq_capabilities(apps, schema_editor):
    Capability = apps.get_model("users", "Capability")
    User = apps.get_model("users", "User")
    UserCapability = apps.get_model("users", "UserCapability")

    view_cap, _ = Capability.objects.get_or_create(name="VIEW_PYQ_INSIGHTS")
    manage_cap, _ = Capability.objects.get_or_create(name="MANAGE_PYQ_PAPERS")

    # Grant both to existing Super Admins (users with CREATE_SCHOOL)
    super_admin_ids = list(
        UserCapability.objects.filter(capability__name="CREATE_SCHOOL")
        .values_list("user_id", flat=True)
        .distinct()
    )
    for uid in super_admin_ids:
        user = User.objects.filter(id=uid).first()
        if user:
            UserCapability.objects.get_or_create(user=user, capability=view_cap)
            UserCapability.objects.get_or_create(user=user, capability=manage_cap)


def remove_pyq_capabilities(apps, schema_editor):
    Capability = apps.get_model("users", "Capability")
    Capability.objects.filter(name__in=["VIEW_PYQ_INSIGHTS", "MANAGE_PYQ_PAPERS"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0015_alter_capability_name"),
    ]

    operations = [
        migrations.RunPython(populate_pyq_capabilities, reverse_code=remove_pyq_capabilities),
    ]

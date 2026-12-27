from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver

from config import DEFAULT_PORT


class Command(StaticRunserver):
    default_port = str(DEFAULT_PORT)

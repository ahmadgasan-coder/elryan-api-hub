from django.urls import path

from . import accounts, collections, environments, personal_environments

urlpatterns = [
    path("session/", accounts.session),
    path("preferences/", accounts.preferences),
    path("login/", accounts.sign_in),
    path("guest/", accounts.enter_guest),
    path("logout/", accounts.sign_out),
    path("activate/", accounts.accept_invite),
    path("users/", accounts.users),
    path("users/<int:user_id>/", accounts.user_detail),
    path("users/<int:user_id>/invite/", accounts.reissue_invite),
    path("mfa/", accounts.mfa),
    path("collections/", collections.collections),
    path("collections/<uuid:collection_id>/", collections.change_collection),
    path("items/", collections.create_item),
    path("items/<uuid:item_id>/", collections.change_item),
    path("import/", collections.import_collection),
    path("targets/", environments.targets),
    path("targets/<uuid:target_id>/", environments.change_target),
    path("personal-environments/", personal_environments.personal_environments),
    path("personal-environments/import/", personal_environments.import_environment),
    path("personal-environments/<uuid:environment_id>/", personal_environments.change_environment),
    path("run/", environments.run),
    path("run/curl/", environments.preview_curl),
    path("run/preview/", environments.preview_run),
    path("events/", environments.events),
]

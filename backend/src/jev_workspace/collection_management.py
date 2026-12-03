"""Historical DingTalk namespace decoder for migration compatibility only.

The old desktop collection controller and its initialization/migration commands
are retired. New collection credentials and targets are managed through Web.
"""
import hashlib


def namespace(saved):
    return "dingtalk:" + hashlib.sha256(saved.get("JEV_DINGTALK_APP_KEY", "unconfigured").encode()).hexdigest()[:32]

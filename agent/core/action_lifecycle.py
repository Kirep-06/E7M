def run_session_action(execute, *, errors, on_error, fallback_home_policy=None, cleanup=None):
    """Run one action, passing its result and handled error to the home policy.

    The policy returns whether its home requirement was satisfied. Cleanup runs
    even if execution or the home policy raises.
    """
    succeeded = False
    failure = None
    try:
        succeeded = execute()
    except errors as error:
        failure = error
        on_error(error)
    finally:
        try:
            home_ok = fallback_home_policy(succeeded, failure) if fallback_home_policy else True
        finally:
            if cleanup is not None:
                cleanup()
    return bool(succeeded and home_ok)

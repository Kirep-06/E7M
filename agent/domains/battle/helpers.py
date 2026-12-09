from agent.core.network_recovery import _NetRecoveryFailed


class BattleError(RuntimeError):
    pass


class BattleReturnedHome(BattleError):
    pass


def recover_battle_network(context, image, guard, *, blocked=False, expected_node=None):
    try:
        return guard.check(context, image, blocked=blocked, force=blocked, expected_node=expected_node)
    except _NetRecoveryFailed as error:
        raise BattleError(str(error)) from error
    except RuntimeError as error:
        raise BattleError("网络恢复动作失败") from error


class BattleStopped(RuntimeError):
    """资源不足等正常停机条件。"""

    def __init__(self, message: str, completed: int = 0):
        super().__init__(message)
        self.completed = completed


def run_battle_action(session, tag, execute, *, on_error=None, before_home=None,
                      fallback_home_policy=None, log_when_stopping=False, errors=(BattleError, ValueError),
                      return_home=None):
    """Treat a controlled battle stop as completion and verify the return home."""
    succeeded = returned = False
    try:
        execute()
        succeeded = True
    except BattleStopped as error:
        print(f"[{tag}] {error}")
        succeeded = True
    except errors as error:
        print(f"[{tag}] {error}")
        if on_error is not None:
            on_error(error)
    finally:
        if before_home is not None:
            before_home()
        if fallback_home_policy is None:
            allowed = session.can_return_home
        else:
            allowed = fallback_home_policy()
        if allowed:
            try:
                returned = (return_home or session.return_home)()
            except BattleError as error:
                print(f"[{tag}] 返回主页失败：{error}")
            if not returned and (log_when_stopping or not session.context.tasker.stopping):
                print(f"[{tag}] 收尾时未能确认主页")
    return succeeded and returned and not session.context.tasker.stopping

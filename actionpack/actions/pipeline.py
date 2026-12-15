from collections import OrderedDict
from inspect import signature
from typing import Callable
from typing import Iterator
from typing import Optional

from actionpack import Action
from actionpack.action import ActionType
from actionpack.actions import Call
from actionpack.utils import Closure
from actionpack.utils import first
from actionpack.utils import key_for
from actionpack.utils import swap


class Pipeline(Action):

    def __init__(
        self,
        action: Action,
        *action_types: ActionType,
        should_raise: bool = False,
        stop_on_failure: bool = False,
    ):
        self.action = action
        self.should_raise = should_raise
        # When set, the first failure is returned as-is and the remaining Actions are never constructed.
        self.stop_on_failure = stop_on_failure

        for action_type in action_types:
            if not isinstance(action_type, ActionType):
                raise TypeError(f'Must be an {ActionType.__name__}: {action_type}')

        self.action_types = action_types

    def instruction(self):
        # Each perform walks its own iterator, so performs share no state.
        action_types = iter(self.action_types)
        return self.flush(self.action, action_types).perform(should_raise=self.should_raise).value

    # recursive
    def flush(self, given_action: Optional[Action] = None, action_types: Optional[Iterator] = None) -> Action:
        if action_types is None:
            action_types = iter(self.action_types)
        next_action_type = next(action_types, None)

        if next_action_type:
            params_dict = OrderedDict(signature(next_action_type.__init__).parameters.items())
            params_dict.pop('self', None)
            params = list(params_dict.keys())
            result = given_action.perform(should_raise=self.should_raise)
            if self.stop_on_failure and not result.successful:
                return Action.Construct(result.value)
            keyed_result = dict(zip(params, [result.value]))
            if next_action_type.__name__ == Pipeline.Fitting.__name__:
                params_dict = OrderedDict(signature(next_action_type.action.__init__).parameters.items())
                params_dict.pop('self', None)
                params = list(params_dict.keys())
                # Copy the Fitting's kwargs so the class-level dict is never written during a perform.
                kwargs = dict(next_action_type.kwargs)
                conduit = first(params)
                key = key_for(Pipeline.Receiver, kwargs)
                if conduit in kwargs and key:
                    params = swap(params, 0, params.index(key))
                keyed_result = dict(zip(params, [keyed_result['action']]))
                if conduit == 'closure':
                    keyed_result['closure'] = Closure(next_action_type.enclose, keyed_result['closure'])
                kwargs.update(keyed_result)
                next_action = next_action_type.action(**kwargs)
            else:
                next_action = next_action_type(**keyed_result)

            return self.flush(next_action, action_types)

        return given_action

    def __iter__(self):
        return iter(self.action_types)

    class Receiver:
        pass

    class Fitting(type):

        @staticmethod
        def init(
            action: ActionType,
            should_raise: bool = False,
            enclose: Callable = None,
            reaction: Call = None,
            *args, **kwargs
        ):
            pass

        @staticmethod
        def instruction(instance):
            action_performance = instance.action.perform(should_raise=instance.should_raise)
            if action_performance.successful and instance.reaction:
                return instance.reaction.perform(should_raise=instance.should_raise)
            return action_performance

        def __new__(
            mcs,
            action: ActionType,
            should_raise: bool = False,
            enclose: Callable = None,
            reaction: Call = None,
            **kwargs
        ):
            dct = dict()
            dct['__init__'] = Pipeline.Fitting.init
            dct['instruction'] = Pipeline.Fitting.instruction
            dct['action'] = action
            dct['enclose'] = enclose
            dct['should_raise'] = should_raise
            dct['reaction'] = reaction
            dct['kwargs'] = kwargs
            cls = type(Pipeline.Fitting.__name__, (Action,), dct)
            return cls

from unittest.mock import Mock

from tests.helpers import join_raincheck_threads

from dj_raincheck.signals import execute_all_queued_functions, start_request_queue
from dj_raincheck.store import add_to_queue, finish_queue


def test_():
    start_request_queue(sender=None)

    # Create mock functions
    mock_func1 = Mock()
    mock_func2 = Mock()

    # Add functions to the queue
    assert add_to_queue((mock_func1, (1, 2), {"a": 1}))
    assert add_to_queue((mock_func2, (3,), {"b": 2}))

    # Execute all queued functions
    execute_all_queued_functions(sender=None)
    join_raincheck_threads()

    # Verify both functions were called with correct arguments
    mock_func1.assert_called_once_with(1, 2, a=1)
    mock_func2.assert_called_once_with(3, b=2)

    # Verify there is no queue after execution
    assert finish_queue() == []
    assert not add_to_queue((mock_func1, (), {}))


def test_finished_without_a_request():
    # Some code sends `request_finished` by itself
    execute_all_queued_functions(sender=None)

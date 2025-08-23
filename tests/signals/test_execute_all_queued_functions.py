from unittest.mock import Mock

from dj_raincheck.signals import execute_all_queued_functions
from dj_raincheck.store import function_queue


def test_():
    # Clear the queue
    function_queue.clear()

    # Create mock functions
    mock_func1 = Mock()
    mock_func2 = Mock()

    # Add functions to the queue
    function_queue.append((mock_func1, (1, 2), {"a": 1}))
    function_queue.append((mock_func2, (3,), {"b": 2}))

    # Execute all queued functions
    execute_all_queued_functions(sender=None)

    # Verify both functions were called with correct arguments
    mock_func1.assert_called_once_with(1, 2, a=1)
    mock_func2.assert_called_once_with(3, b=2)

    # Verify the queue is empty after execution
    assert len(function_queue) == 0

    # TODO: verify that the functions got called in FIFO order

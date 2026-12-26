from unittest.mock import Mock

from dj_raincheck.runner import execute_function


def test_function():
    mock_func = Mock()
    test_args = (1, 2, 3)
    test_kwargs = {"a": 1, "b": 2}

    execute_function(mock_func, *test_args, **test_kwargs)

    mock_func.assert_called_once_with(*test_args, **test_kwargs)


def test_function_with_exception(caplog):
    expected = "Test error"

    mock_func = Mock(side_effect=Exception(expected))

    # This should not raise an exception, but an error should be logged
    execute_function(mock_func, 1, 2, a=3)

    # Verify the function was called
    mock_func.assert_called_once_with(1, 2, a=3)

    actual = caplog.text

    assert expected in actual


def test_function_with_func_kwarg():
    mock_func = Mock()

    execute_function(mock_func, func=1)

    mock_func.assert_called_once_with(func=1)

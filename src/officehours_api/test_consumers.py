"""
Tests for WebSocket input validation in QueueConsumer and UserConsumer (issue #858).

Run with:
    docker compose run --rm web python manage.py test officehours_api.test_consumers
"""
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase, TestCase

from officehours_api.consumers import (
    INVALID_ID_CLOSE_CODE, NOT_FOUND_CLOSE_CODE,
    QueueConsumer, UserConsumer, parse_url_id,
)
from officehours_api.models import Queue, User
from officehours_api.routing import websocket_urlpatterns


# Values the URL router (r'\w+') lets through but that are not valid IDs.
MALFORMED_IDS = ['abc', '1_000', '0', '00', '٣', '12abc']
# Longer than Python's default int() string limit (4300 digits).
OVERSIZED_ID = '9' * 5000


def make_consumer(consumer_class, user, **url_kwargs):
    """
    Build a consumer with a fake scope and channel layer so connect() and
    disconnect() can be called directly, without Redis or a running server.
    """
    consumer = consumer_class()
    consumer.scope = {
        'user': user,
        'url_route': {'args': (), 'kwargs': url_kwargs},
    }
    consumer.channel_name = 'test-channel'
    consumer.channel_layer = mock.Mock()
    consumer.channel_layer.group_add = mock.AsyncMock()
    consumer.channel_layer.group_discard = mock.AsyncMock()
    consumer.accept = mock.Mock()
    consumer.close = mock.Mock()
    consumer.send_json = mock.Mock()
    return consumer


class ParseUrlIdTestCase(TestCase):
    def scope(self, **kwargs):
        return {'url_route': {'args': (), 'kwargs': kwargs}}

    def test_valid_id(self):
        self.assertEqual(parse_url_id(self.scope(queue_id='42'), 'queue_id'), 42)

    def test_malformed_ids(self):
        for raw in MALFORMED_IDS:
            with self.subTest(raw=raw):
                self.assertIsNone(parse_url_id(self.scope(queue_id=raw), 'queue_id'))

    def test_oversized_id(self):
        self.assertIsNone(parse_url_id(self.scope(queue_id=OVERSIZED_ID), 'queue_id'))

    def test_missing_kwarg(self):
        self.assertIsNone(parse_url_id(self.scope(), 'queue_id'))

    def test_missing_url_route(self):
        self.assertIsNone(parse_url_id({}, 'queue_id'))

    def test_non_string_value(self):
        self.assertIsNone(parse_url_id(self.scope(queue_id=None), 'queue_id'))


class QueueConsumerValidationTestCase(TestCase):
    def setUp(self):
        self.host = User.objects.create(username='host', email='host@example.com')
        self.queue = Queue.objects.create(name='ValidationTest')
        self.queue.hosts.set([self.host])

    def test_malformed_queue_id_closes_with_4405(self):
        for raw in MALFORMED_IDS:
            with self.subTest(raw=raw):
                consumer = make_consumer(QueueConsumer, self.host, queue_id=raw)
                consumer.connect()
                consumer.accept.assert_called_once()
                consumer.close.assert_called_once_with(code=INVALID_ID_CLOSE_CODE)
                consumer.channel_layer.group_add.assert_not_called()

    def test_missing_queue_id_closes_with_4405(self):
        consumer = make_consumer(QueueConsumer, self.host)
        consumer.connect()
        consumer.close.assert_called_once_with(code=INVALID_ID_CLOSE_CODE)

    def test_nonexistent_queue_closes_with_4404(self):
        consumer = make_consumer(QueueConsumer, self.host, queue_id=str(self.queue.id + 1000))
        consumer.connect()
        consumer.accept.assert_called_once()
        consumer.close.assert_called_once_with(code=NOT_FOUND_CLOSE_CODE)
        consumer.channel_layer.group_add.assert_not_called()

    def test_unauthenticated_is_rejected_before_validation(self):
        consumer = make_consumer(QueueConsumer, AnonymousUser(), queue_id='abc')
        consumer.connect()
        consumer.accept.assert_not_called()
        consumer.close.assert_called_once_with()

    def test_valid_queue_connects_and_sends_init(self):
        consumer = make_consumer(QueueConsumer, self.host, queue_id=str(self.queue.id))
        consumer.connect()
        consumer.channel_layer.group_add.assert_awaited_once_with(
            f'queue_{self.queue.id}', 'test-channel'
        )
        consumer.accept.assert_called_once()
        consumer.close.assert_not_called()
        self.assertEqual(consumer.send_json.call_args.args[0]['type'], 'init')

    def test_disconnect_after_rejection_does_not_leave_group(self):
        consumer = make_consumer(QueueConsumer, self.host, queue_id='abc')
        consumer.connect()
        consumer.disconnect(INVALID_ID_CLOSE_CODE)  # must not raise
        consumer.channel_layer.group_discard.assert_not_called()

    def test_disconnect_after_success_leaves_group(self):
        consumer = make_consumer(QueueConsumer, self.host, queue_id=str(self.queue.id))
        consumer.connect()
        consumer.disconnect(1000)
        consumer.channel_layer.group_discard.assert_awaited_once_with(
            f'queue_{self.queue.id}', 'test-channel'
        )


class UserConsumerValidationTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='me', email='me@example.com')
        self.other = User.objects.create(username='other', email='other@example.com')

    def test_malformed_user_id_closes_with_4405(self):
        # Before the fix, int("abc") raised ValueError here (abnormal close 1006).
        for raw in MALFORMED_IDS:
            with self.subTest(raw=raw):
                consumer = make_consumer(UserConsumer, self.user, user_id=raw)
                consumer.connect()
                consumer.accept.assert_called_once()
                consumer.close.assert_called_once_with(code=INVALID_ID_CLOSE_CODE)
                consumer.channel_layer.group_add.assert_not_called()

    def test_oversized_user_id_closes_with_4405(self):
        consumer = make_consumer(UserConsumer, self.user, user_id=OVERSIZED_ID)
        consumer.connect()
        consumer.close.assert_called_once_with(code=INVALID_ID_CLOSE_CODE)

    def test_missing_user_id_closes_with_4405(self):
        consumer = make_consumer(UserConsumer, self.user)
        consumer.connect()
        consumer.close.assert_called_once_with(code=INVALID_ID_CLOSE_CODE)

    def test_unauthenticated_is_rejected(self):
        consumer = make_consumer(UserConsumer, AnonymousUser(), user_id=str(self.user.id))
        consumer.connect()
        consumer.accept.assert_not_called()
        consumer.close.assert_called_once_with()

    def test_unauthenticated_with_malformed_id_is_rejected(self):
        consumer = make_consumer(UserConsumer, AnonymousUser(), user_id='abc')
        consumer.connect()
        consumer.accept.assert_not_called()
        consumer.close.assert_called_once_with()

    def test_other_users_id_is_rejected(self):
        consumer = make_consumer(UserConsumer, self.user, user_id=str(self.other.id))
        consumer.connect()
        consumer.accept.assert_not_called()
        consumer.close.assert_called_once_with()
        consumer.channel_layer.group_add.assert_not_called()

    def test_own_id_connects_and_sends_init(self):
        consumer = make_consumer(UserConsumer, self.user, user_id=str(self.user.id))
        consumer.connect()
        consumer.channel_layer.group_add.assert_awaited_once_with(
            f'user_{self.user.id}', 'test-channel'
        )
        consumer.accept.assert_called_once()
        consumer.close.assert_not_called()
        self.assertEqual(consumer.send_json.call_args.args[0]['type'], 'init')

    def test_disconnect_after_rejection_does_not_raise(self):
        # Before the fix, disconnect() raised AttributeError because _user_id was never set.
        consumer = make_consumer(UserConsumer, self.user, user_id='abc')
        consumer.connect()
        consumer.disconnect(INVALID_ID_CLOSE_CODE)
        consumer.channel_layer.group_discard.assert_not_called()

    def test_disconnect_after_success_leaves_group(self):
        consumer = make_consumer(UserConsumer, self.user, user_id=str(self.user.id))
        consumer.connect()
        consumer.disconnect(1000)
        consumer.channel_layer.group_discard.assert_awaited_once_with(
            f'user_{self.user.id}', 'test-channel'
        )


class WebSocketRoutingTestCase(SimpleTestCase):
    """
    Checks which paths the URL router sends to each consumer, so router-level
    rejection is tested separately from consumer-level validation.
    """
    def resolve(self, path):
        for pattern in websocket_urlpatterns:
            match = pattern.resolve(path)
            if match:
                return match
        return None

    def test_malformed_ids_reach_the_consumers(self):
        # The routes match r'\w+', so the consumers must validate these themselves.
        for path, consumer_class in [
            ('ws/users/abc/', UserConsumer),
            ('ws/queues/abc/', QueueConsumer),
            ('ws/users/1_000/', UserConsumer),
        ]:
            with self.subTest(path=path):
                match = self.resolve(path)
                self.assertIsNotNone(match)
                self.assertIs(match.func.consumer_class, consumer_class)

    def test_missing_id_is_rejected_by_router(self):
        # These never reach a consumer: the router has no matching route.
        for path in ['ws/users/', 'ws/queues/', 'ws/users/1/2/', 'ws/users/a-b/']:
            with self.subTest(path=path):
                self.assertIsNone(self.resolve(path))

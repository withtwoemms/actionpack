from unittest import TestCase

from actionpack.either import Either
from actionpack.either import Left
from actionpack.either import Right


class EitherTest(TestCase):

    def test_Left_and_Right_carry_value(self):
        self.assertEqual(Left('failure').value, 'failure')
        self.assertEqual(Right('success').value, 'success')

    def test_equality_requires_same_side_and_value(self):
        self.assertEqual(Right(1), Right(1))
        self.assertNotEqual(Right(1), Left(1))
        self.assertNotEqual(Right(1), Right(2))

    def test_hashable(self):
        self.assertEqual(len({Right(1), Right(1), Left(1)}), 2)

    def test_repr_names_the_side(self):
        self.assertEqual(repr(Left('x')), "Left('x')")
        self.assertIsInstance(Left('x'), Either)

from django.test import TestCase
from taptap.models import Taptap
from django.utils import timezone
from django.urls import reverse
from accounts.models import MyUser

# models test
class TaptapTest(TestCase):

    def create_taptap(self,score="400"):
            user=MyUser(username='temitayo',password='texplode',phone_number='07063419292',first_name='akanbi',last_name='bakare',email='bakakan@gmail.com')
            return Taptap(player=user, score=score, timestamp=timezone.now())

    def test_taptap_creation(self):
        w = self.create_taptap()
        self.assertTrue(isinstance(w, Taptap))
        self.assertEqual(w.__str__(), 'Score for %s'%w.player)

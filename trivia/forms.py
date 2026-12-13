import csv
import io

from django import forms
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import MyUser

from .game import NOT_ELIGIBLE, is_eligible
from .models import Campaign, GameMode, Player, Question, Ward, WhitelistedNumber
from .phones import normalise_phone

PHONE_INPUT = {'inputmode': 'tel', 'autocomplete': 'tel', 'placeholder': '0803 123 4567'}


def clean_phone(raw):
    phone = normalise_phone(raw)
    if not phone:
        raise ValidationError('Enter a Nigerian mobile number, like 0803 123 4567.')
    return phone


class ProfileForm(forms.Form):
    ward = forms.ModelChoiceField(queryset=Ward.objects.all(), empty_label='Choose your ward')
    village = forms.CharField(max_length=100)
    accept_terms = forms.BooleanField(
        label='I agree to the terms and conditions',
        error_messages={'required': 'You need to accept the terms and conditions to continue.'})

    def save_player(self, user):
        return Player.objects.update_or_create(user=user, defaults={
            'ward': self.cleaned_data['ward'], 'village': self.cleaned_data['village'],
            'terms_accepted_at': timezone.now()})[0]


class RegisterForm(ProfileForm):
    phone = forms.CharField(label='Phone number', max_length=20, widget=forms.TextInput(attrs=PHONE_INPUT))
    password = forms.CharField(
        min_length=6, help_text='At least 6 characters. You will use it to log in.',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    field_order = ['phone', 'ward', 'village', 'password', 'accept_terms']

    def clean_phone(self):
        phone = clean_phone(self.cleaned_data['phone'])
        if not is_eligible(phone):
            raise ValidationError(NOT_ELIGIBLE, code='not_eligible')
        if MyUser.objects.filter(phone_number=phone).exists() or MyUser.objects.filter(username=phone).exists():
            raise ValidationError('This number is already registered. Please log in instead.')
        return phone

    @transaction.atomic
    def save(self):
        phone = self.cleaned_data['phone']
        user = MyUser(username=phone, phone_number=phone)
        user.set_password(self.cleaned_data['password'])
        user.save()
        self.save_player(user)
        return user


class LoginForm(forms.Form):
    username = forms.CharField(label='Phone number', widget=forms.TextInput(attrs=PHONE_INPUT | {'autocomplete': 'username', 'inputmode': 'text'}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def clean(self):
        data = super().clean()
        name, password = data.get('username'), data.get('password')
        if name and password:
            phone = normalise_phone(name)
            if phone:  # accounts from before this version have a separate username
                owner = MyUser.objects.filter(phone_number__in=[phone, '0' + phone[3:]]).first()
                name = owner.username if owner else phone
            self.user = authenticate(username=name, password=password)
            if self.user is None:
                raise ValidationError('That phone number and password do not match.')
        return data


# ---- Staff portal ----

class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ['difficulty', 'text', 'option_a', 'option_b', 'option_c', 'option_d', 'answer', 'is_active']
        widgets = {'text': forms.Textarea(attrs={'rows': 3})}


class CampaignForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = ['party_name', 'party_short_name', 'logo', 'song', 'website_url', 'starts_at', 'ends_at',
                  'games_per_3_hours', 'payouts_enabled', 'terms']
        widgets = {
            'starts_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'ends_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'terms': forms.Textarea(attrs={'rows': 18}),
        }
        help_texts = {
            'logo': 'PNG or JPG. Shown on every page.',
            'song': 'MP3, M4A, OGG or WAV. Plays during a game; players can mute it. The original soundtrack plays until you add one.',
            'starts_at': 'Lagos time. Leave empty to open straight away.',
            'ends_at': 'Lagos time.',
            'payouts_enabled': 'While off, winners wait in the Winners list and nothing is sent.',
        }


class LabelledForm(forms.ModelForm):
    """For rows in a table, where there is no visible label beside each box."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['aria-label'] = '%s %s' % (self.instance if self.instance.pk else 'New', field.label)


GameModeFormSet = forms.modelformset_factory(
    GameMode, form=LabelledForm, fields=['easy_count', 'medium_count', 'hard_count', 'seconds', 'reward'], extra=0)
WardFormSet = forms.modelformset_factory(Ward, form=LabelledForm, fields=['name'], extra=2)


def read_rows(upload):
    """Rows of text from a .csv or .xlsx upload."""
    name = upload.name.lower()
    try:
        if name.endswith('.csv'):
            rows = list(csv.reader(io.StringIO(upload.read().decode('utf-8-sig'))))
        elif name.endswith('.xlsx'):
            import openpyxl
            sheet = openpyxl.load_workbook(upload, read_only=True, data_only=True).worksheets[0]
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        else:
            raise ValidationError('Upload an Excel (.xlsx) or CSV file.')
    except ValidationError:
        raise
    except Exception:
        raise ValidationError('This file could not be read. Save it again as .xlsx or .csv and retry.')

    def text(value):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return '' if value is None else str(value).strip()
    return [[text(v) for v in row] for row in rows]


class QuestionUploadForm(forms.Form):
    COLUMNS = ['Difficulty', 'Question', 'A', 'B', 'C', 'D', 'Answer']
    file = forms.FileField(label='Question file', help_text='Excel (.xlsx) or CSV, in the template layout.')
    replace = forms.BooleanField(
        required=False, label='Retire the current questions',
        help_text='Takes existing questions of the uploaded difficulties out of play, so only the new set is used.')

    def clean_file(self):
        rows = read_rows(self.cleaned_data['file'])
        if not rows or [c.casefold() for c in rows[0][:7]] != [c.casefold() for c in self.COLUMNS]:
            raise ValidationError('The first row must be: %s.' % ', '.join(self.COLUMNS))
        self.questions, errors = [], []
        for number, row in enumerate(rows[1:], 2):
            if not any(row):
                continue
            row = (row + [''] * 7)[:7]
            question = Question(
                difficulty=row[0].lower(), text=row[1], option_a=row[2], option_b=row[3],
                option_c=row[4], option_d=row[5], answer=row[6].upper())
            try:
                question.full_clean()
                self.questions.append(question)
            except ValidationError as error:
                errors.append('Row %d: %s' % (number, ' '.join(
                    ('%s: ' % Question._meta.get_field(f).verbose_name if f != '__all__' else '') + ' '.join(m)
                    for f, m in error.message_dict.items())))
        if errors:
            more = ['...and %d more rows.' % (len(errors) - 15)] if len(errors) > 15 else []
            raise ValidationError(['Nothing was uploaded. Please fix these rows:'] + errors[:15] + more)
        if not self.questions:
            raise ValidationError('There are no questions in this file.')
        return self.cleaned_data['file']

    @transaction.atomic
    def save(self, user):
        """Returns (added, skipped as duplicates)."""
        if self.cleaned_data['replace']:
            Question.objects.filter(is_active=True, difficulty__in={q.difficulty for q in self.questions}).update(is_active=False)
        key = lambda d, t: (d, ' '.join(t.split()).casefold())
        existing = {key(d, t) for d, t in Question.objects.filter(is_active=True).values_list('difficulty', 'text')}
        new = []
        for question in self.questions:
            k = key(question.difficulty, question.text)
            if k not in existing:
                existing.add(k)
                question.created_by = user
                new.append(question)
        Question.objects.bulk_create(new, batch_size=500)
        return len(new), len(self.questions) - len(new)


class NumbersForm(forms.Form):
    numbers = forms.CharField(
        required=False, label='Paste numbers', widget=forms.Textarea(attrs={'rows': 5, 'placeholder': '08031234567\n08051234567'}),
        help_text='One per line, or separated by commas.')
    file = forms.FileField(required=False, label='Or upload a file', help_text='Excel (.xlsx) or CSV. Every phone number in it is added.')

    def clean(self):
        data = super().clean()
        cells = data.get('numbers', '').replace(',', '\n').replace(';', '\n').splitlines()
        if data.get('file'):
            cells += [cell for row in read_rows(data['file']) for cell in row if sum(c.isdigit() for c in cell) >= 7]
        cells = [c.strip() for c in cells if c.strip()]
        if not cells:
            raise ValidationError('Paste some numbers or choose a file.')
        self.invalid = [c for c in cells if not normalise_phone(c)]
        self.valid = {normalise_phone(c) for c in cells} - {None}
        return data

    def save(self, user):
        before = WhitelistedNumber.objects.count()
        WhitelistedNumber.objects.bulk_create(
            [WhitelistedNumber(phone=p, added_by=user) for p in sorted(self.valid)], ignore_conflicts=True, batch_size=500)
        return WhitelistedNumber.objects.count() - before

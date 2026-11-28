from django import forms
from django.contrib.auth.models import User
from .models import GapAnalysisMetric, Resource, UserSettings

class ResourceForm(forms.ModelForm):
    class Meta:
        model = Resource
        fields = ['name', 'description', 'resource_type', 'category', 'file', 'url']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'w-full p-2 border rounded', 'placeholder': 'Resource Name'}),
            'description': forms.Textarea(attrs={'class': 'w-full p-2 border rounded', 'rows': 2, 'placeholder': 'Brief description'}),
            'resource_type': forms.Select(attrs={'class': 'w-full p-2 border rounded', 'onchange': 'toggleResourceFields(this.value)'}),
            'category': forms.Select(attrs={'class': 'w-full p-2 border rounded'}),
            'file': forms.FileInput(attrs={'class': 'w-full p-2 border rounded'}),
            'url': forms.URLInput(attrs={'class': 'w-full p-2 border rounded', 'placeholder': 'https://...'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        resource_type = cleaned_data.get('resource_type')
        file = cleaned_data.get('file')
        url = cleaned_data.get('url')

        if resource_type == 'file' and not file:
            self.add_error('file', 'Please upload a file for this resource type.')
        elif resource_type == 'link' and not url:
            self.add_error('url', 'Please provide a URL for this resource type.')
        
        return cleaned_data
from gtm.models import ActionItem

class GapAnalysisMetricForm(forms.ModelForm):
    # Use choice fields so Category and Metric pull from database-defined choices
    category = forms.ChoiceField(
        choices=GapAnalysisMetric.CATEGORY_CHOICES,
        widget=forms.Select(attrs={'class': 'w-full p-2 border rounded'})
    )

    metric = forms.ChoiceField(
        choices=[(k, k) for k in GapAnalysisMetric.METRIC_FIELD_MAPPING.keys()],
        widget=forms.Select(attrs={'class': 'w-full p-2 border rounded'})
    )

    class Meta:
        model = GapAnalysisMetric
        fields = ['category', 'metric', 'current', 'target', 'priority', 'recommendation']
        widgets = {
            'current': forms.NumberInput(attrs={'class': 'w-full p-2 border rounded'}),
            'target': forms.NumberInput(attrs={'class': 'w-full p-2 border rounded'}),
            'priority': forms.Select(attrs={'class': 'w-full p-2 border rounded'}),
            'recommendation': forms.Textarea(attrs={'class': 'w-full p-2 border rounded', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # If editing an existing instance, keep the metric choices but ensure the current value is present
        if self.instance and self.instance.metric:
            metric_value = self.instance.metric
            if metric_value not in dict(self.fields['metric'].choices):
                # Add current metric to choices so it can be displayed for existing records
                self.fields['metric'].choices = [(metric_value, metric_value)] + list(self.fields['metric'].choices)

    def clean(self):
        cleaned_data = super().clean()
        metric = cleaned_data.get('metric')
        current = cleaned_data.get('current')
        target = cleaned_data.get('target')
        if metric and current is not None and target is not None:
            # Mirrors the AI-path's own direction rule (dashboard/views/helpers.py):
            # CAC Payback Period is "lower is better", everything else "higher is better".
            if metric == 'CAC Payback Period' and target >= current:
                self.add_error('target', "For CAC Payback Period, target should be lower than current (shorter payback is better).")
            elif metric != 'CAC Payback Period' and target <= current:
                self.add_error('target', "Target should be higher than current for this metric.")
        return cleaned_data


class GapMeasurementForm(forms.Form):
    value = forms.FloatField(
        label="Measured value",
        widget=forms.NumberInput(attrs={'class': 'w-full p-2 border rounded', 'step': 'any', 'autofocus': True})
    )
    note = forms.CharField(
        required=False,
        max_length=240,
        label="Note (optional)",
        widget=forms.TextInput(attrs={'class': 'w-full p-2 border rounded', 'placeholder': 'Where this number comes from, e.g. CRM report for June'})
    )

class ActionItemForm(forms.ModelForm):
    due_date = forms.DateField(
        required=False, 
        input_formats=['%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d'],
        widget=forms.DateInput(attrs={'class': 'w-full p-2 border rounded', 'type': 'date'})
    )
    assigned_to = forms.ModelChoiceField(
        queryset=User.objects.none(),  # Start with empty, will be set in __init__
        required=False,
        empty_label="Select team member...",
        widget=forms.Select(attrs={'class': 'w-full p-2 border rounded'})
    )

    def __init__(self, *args, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)
        
        if workspace:
            try:
                # Get team members from the workspace
                from gtm.models_workspace import WorkspaceMembership
                memberships = WorkspaceMembership.objects.filter(workspace=workspace).select_related('user')
                user_ids = [m.user.id for m in memberships]
                self.fields['assigned_to'].queryset = User.objects.filter(id__in=user_ids)
            except Exception as e:
                # Fallback to empty queryset if workspace model issues
                self.fields['assigned_to'].queryset = User.objects.none()
        else:
            self.fields['assigned_to'].queryset = User.objects.none()

    class Meta:
        model = ActionItem
        fields = ['note', 'status', 'due_date', 'assigned_to']
        widgets = {
            'note': forms.TextInput(attrs={'class': 'w-full p-2 border rounded', 'placeholder': 'Task description'}),
            'status': forms.Select(attrs={'class': 'w-full p-2 border rounded'}),
        }


class UserProfileForm(forms.ModelForm):
    first_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={'class': 'w-full p-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-transparent', 'placeholder': 'First Name'})
    )
    last_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={'class': 'w-full p-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-transparent', 'placeholder': 'Last Name'})
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={'class': 'w-full p-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-transparent', 'placeholder': 'Email Address'})
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']


class UserSettingsForm(forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = [
            'email_task_assigned', 'email_task_completed', 'email_workspace_invite', 'email_ai_insights',
            'inapp_task_assigned', 'inapp_task_completed', 'inapp_workspace_activity', 'inapp_ai_insights'
        ]
        widgets = {
            'email_task_assigned': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'email_task_completed': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'email_workspace_invite': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'email_ai_insights': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'inapp_task_assigned': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'inapp_task_completed': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'inapp_workspace_activity': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
            'inapp_ai_insights': forms.CheckboxInput(attrs={'class': 'w-4 h-4 rounded'}),
        }
        labels = {
            'email_task_assigned': 'Task Assigned',
            'email_task_completed': 'Task Completed',
            'email_workspace_invite': 'Workspace Invitation',
            'email_ai_insights': 'AI Insights',
            'inapp_task_assigned': 'Task Assigned',
            'inapp_task_completed': 'Task Completed',
            'inapp_workspace_activity': 'Workspace Activity',
            'inapp_ai_insights': 'AI Insights',
        }


class AutomationForm(forms.Form):
    """Builds an Automation from a person's input. The rules are the engine's
    own (gtm.automations.validate), so a rule made here is held to exactly the
    same checks as one an agent proposes in a plan; this form only turns
    missing fields into plain messages first."""

    FIELD = 'w-full p-2 border rounded'

    name = forms.CharField(
        max_length=120, label="Name",
        widget=forms.TextInput(attrs={'class': FIELD, 'placeholder': 'e.g. Weekly win rate check'}),
    )
    trigger = forms.ChoiceField(label="When", choices=[], widget=forms.Select(attrs={'class': FIELD}))
    metric = forms.ChoiceField(
        label="Gap metric", required=False,
        choices=[('', 'Choose a metric')] + list(GapAnalysisMetric.METRIC_CHOICES),
        widget=forms.Select(attrs={'class': FIELD}),
    )
    frequency = forms.ChoiceField(
        label="Check", choices=[], initial='weekly', widget=forms.Select(attrs={'class': FIELD}),
    )
    action = forms.ChoiceField(label="Then", choices=[], initial='notify', widget=forms.Select(attrs={'class': FIELD}))
    note = forms.CharField(
        required=False, max_length=200, label="Task",
        widget=forms.TextInput(attrs={'class': FIELD, 'placeholder': 'What the task should say'}),
    )
    assignee = forms.CharField(
        required=False, max_length=120, label="Assign to (optional)",
        widget=forms.TextInput(attrs={'class': FIELD, 'placeholder': 'A teammate or agent name'}),
    )
    due_in_days = forms.IntegerField(
        required=False, min_value=0, max_value=365, label="Due in days (optional)",
        widget=forms.NumberInput(attrs={'class': FIELD}),
    )
    recipients = forms.CharField(
        required=False, max_length=300, label="Notify", initial='admins',
        help_text="Teammate names separated by commas, or 'admins' for everyone who can approve agent runs.",
        widget=forms.TextInput(attrs={'class': FIELD}),
    )
    message = forms.CharField(
        required=False, max_length=500, label="Message",
        widget=forms.TextInput(attrs={'class': FIELD, 'placeholder': 'What the notification should say'}),
    )

    def __init__(self, *args, workspace, **kwargs):
        from gtm.models_automations import Automation

        super().__init__(*args, **kwargs)
        self.workspace = workspace
        self.fields['trigger'].choices = Automation.TRIGGER_CHOICES
        self.fields['frequency'].choices = Automation.FREQUENCY_CHOICES
        self.fields['action'].choices = Automation.ACTION_CHOICES

    def build_config(self):
        data = self.cleaned_data
        config = {}
        if data['trigger'] == 'metric_off_target':
            config['metric'] = data['metric']
        if data['action'] == 'create_task':
            config['note'] = data['note'].strip()
            if data['assignee'].strip():
                config['assignee'] = data['assignee'].strip()
            if data['due_in_days']:
                config['due_in_days'] = data['due_in_days']
        else:
            config['recipients'] = [r.strip() for r in data['recipients'].split(',') if r.strip()]
            config['message'] = data['message'].strip()
        return config

    def clean(self):
        from gtm.automations import validate

        data = super().clean()
        if self.errors:
            return data
        if data['trigger'] == 'metric_off_target' and not data['metric']:
            self.add_error('metric', "Choose the gap metric to watch.")
        if data['action'] == 'create_task' and not data['note'].strip():
            self.add_error('note', "Say what the task should be.")
        if data['action'] == 'notify':
            if not data['recipients'].strip():
                self.add_error('recipients', "Say who to notify.")
            if not data['message'].strip():
                self.add_error('message', "Write the message to send.")
        if self.errors:
            return data
        problems = validate(self.workspace, data['trigger'], data['frequency'], data['action'], self.build_config())
        if problems:
            raise forms.ValidationError(problems)
        return data

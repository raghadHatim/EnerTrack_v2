from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import force_bytes, force_str
from django.core.mail import send_mail
from django.template.loader import render_to_string
from .forms import SignUpForm, EmailLoginForm, ForgotPasswordForm, SetNewPasswordForm
from dashboard.views import home_view  # noqa: F401  (the dashboard page and its data live in the dashboard app)



def login_view(request):
    if request.method == 'POST':
        form = EmailLoginForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data.get('email')
            password = form.cleaned_data.get('password')

            user_obj = User.objects.filter(email=email).first()
            if user_obj:
                username = user_obj.username
                user = authenticate(request, username=username, password=password)
            else:
                user = None

            if user is not None:
                login(request, user)
                return redirect('home')
            else:
                return render(request, 'accounts/login.html', {'form': form, 'error': 'Email or password is incorrect'})
    else:
        form = EmailLoginForm()
    return render(request, 'accounts/login.html', {'form': form})


def logout_view(request):
    logout(request)
    return redirect('login')


def signup_view(request):
    if request.method == 'POST':
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('home')
    else:
        form = SignUpForm()
    return render(request, 'accounts/signup.html', {'form': form})


def forgot_password_view(request):
    sent = False
    if request.method == 'POST':
        form = ForgotPasswordForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data.get('email')
            user = User.objects.filter(email=email).first()
            if user:   # unknown e-mails get the same answer, without sending anything
                uid = urlsafe_base64_encode(force_bytes(user.pk))
                token = default_token_generator.make_token(user)
                reset_link = request.build_absolute_uri(f'/accounts/reset-password/{uid}/{token}/')

                send_mail(
                    subject=' Reset password - EnerTrack',
                    message=f'Click the following link to reset your password:\n{reset_link}',
                    from_email=None,
                    recipient_list=[email],
                    fail_silently=False,
                )
            sent = True
    else:
        form = ForgotPasswordForm()
    return render(request, 'accounts/forgot_password.html', {'form': form, 'sent': sent})


def reset_password_view(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is not None and default_token_generator.check_token(user, token):
        if request.method == 'POST':
            form = SetNewPasswordForm(request.POST)
            if form.is_valid():
                user.set_password(form.cleaned_data['password1'])
                user.save()
                return redirect('login')
        else:
            form = SetNewPasswordForm()
        return render(request, 'accounts/reset_password.html', {'form': form, 'valid_link': True})
    else:
        return render(request, 'accounts/reset_password.html', {'valid_link': False})
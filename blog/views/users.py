"""Staff page: user management."""
from django.shortcuts import (

    render,
    redirect

)



from django.contrib.auth.decorators import (
    login_required
)




from django.db.models import Count

from accounts.models import CustomUser

from django.contrib.admin.views.decorators import staff_member_required







@staff_member_required
@login_required
def manage_users(request):

    # ADMIN ONLY

    if not request.user.is_superuser:

        return redirect(
            'dashboard'
        )

    # Post counts in the same query instead of one COUNT per user.
    users = CustomUser.objects.annotate(
        post_total=Count('posts')
    ).order_by(
        '-date_joined'
    )

    context = {

        'users': users,

    }

    return render(

        request,

        'blog/manage_users.html',

        context

    )
